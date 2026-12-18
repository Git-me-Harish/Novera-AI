"""
Complete retrieval pipeline orchestrator.
Coordinates query processing, hybrid search, reranking, and context assembly.
"""
import re
import time
from typing import List, Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from loguru import logger

from app.core.config import settings
from app.services.knowledge.scope import KnowledgeScope
from app.services.retrieval.query_processor import query_processor
from app.services.retrieval.hybrid_search import hybrid_search_service
from app.services.retrieval.reranker import reranking_service
from app.core.rag_trace import get_current_trace
from app.core.rag_trace import hash_value

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.services.generation.context_manager import ConversationContext


_EXCERPT_CHARS = 600


# ── Evidence selection ──────────────────────────────────────────────────────

# Rescue a lexical match only when the cross-encoder gives it at least a weak
# signal and it contains most of the question's distinctive words; the old
# rescue added the top keyword hit unconditionally, bypassing the floor.
RESCUE_MIN_RERANK = 0.05
RESCUE_MIN_TERM_COVERAGE = 0.6
DUPLICATE_OVERLAP = 0.8
_STOPWORDS = frozenset("""a an and are as at be by can do does for from has have how i in is it its of on or
should that the this to was were what when where which who why will with""".split())


def _terms(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if t not in _STOPWORDS and len(t) > 1}


def _term_coverage(query: str, content: str) -> float:
    wanted = _terms(query)
    if not wanted:
        return 0.0
    have = _terms(content)
    # Prefix match mirrors the keyword index ("repay" ~ "repayment").
    hits = sum(1 for w in wanted if w in have or (len(w) >= 4 and any(h.startswith(w) for h in have)))
    return hits / len(wanted)


def _near_duplicate(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """Consecutive chunks overlap by design; two passages sharing most of
    their words add tokens without adding evidence."""
    ta, tb = _terms(a.get("content", "")), _terms(b.get("content", ""))
    if not ta or not tb:
        return False
    return len(ta & tb) / min(len(ta), len(tb)) >= DUPLICATE_OVERLAP


def select_evidence(
    scored: List[Dict[str, Any]],
    *,
    query: str,
    degraded: bool,
    chunk_cap: int,
    token_budget: int,
) -> List[Dict[str, Any]]:
    """Choose the passages the generator sees, best first.

    * Cross-encoder scores below MIN_RERANK_SCORE are dropped: weak evidence
      invites plausible but unsupported answers.
    * Without a reranker (outage, disabled), fused order is kept and a passage
      needs a cosine similarity above the threshold or a top-3 keyword rank;
      the rerank floor is meaningless on fused scores.
    * Near-duplicates are skipped, then the chunk cap and token budget apply
      (the best passage is always kept).
    * One guarded keyword rescue may be appended.
    """
    def relevant(chunk: Dict[str, Any]) -> bool:
        if not degraded:
            return float(chunk.get("rerank_score") or 0.0) >= settings.min_rerank_score
        if int(chunk.get("keyword_rank") or 99) <= 3:
            return True
        return float(chunk.get("similarity_score") or chunk.get("semantic_score") or 0.0) >= settings.similarity_threshold

    selected: List[Dict[str, Any]] = []
    used = 0
    for chunk in scored:
        if len(selected) >= chunk_cap or not relevant(chunk):
            continue
        if any(_near_duplicate(chunk, kept) for kept in selected):
            continue
        tokens = int(chunk.get("token_count") or 0)
        if selected and used + tokens > token_budget:
            continue
        selected.append(chunk)
        used += tokens

    if not degraded:
        rescue = next((c for c in scored if c.get("keyword_rank") == 1), None)
        if (
            rescue is not None
            and all(c.get("chunk_id") != rescue.get("chunk_id") for c in selected)
            and float(rescue.get("rerank_score") or 0.0) >= RESCUE_MIN_RERANK
            and _term_coverage(query, rescue.get("content", "")) >= RESCUE_MIN_TERM_COVERAGE
            and len(selected) < chunk_cap
            and used + int(rescue.get("token_count") or 0) <= token_budget
        ):
            selected.append({**rescue, "retrieval_rescue": "keyword_exact_match"})
    return selected


def _excerpt(content: str) -> str:
    """First ~600 characters of a chunk, cut at a word boundary."""
    text = " ".join((content or "").split())
    if len(text) <= _EXCERPT_CHARS:
        return text
    return text[:_EXCERPT_CHARS].rsplit(" ", 1)[0] + "…"


class RetrievalPipeline:
    """
    Complete retrieval pipeline for RAG system.
    Orchestrates: Query Processing → Hybrid Search → Reranking → Context Assembly
    """
    
    def __init__(self):
        self.max_context_tokens = settings.max_context_tokens
        self.rerank_enabled = True
    
    async def retrieve(
        self,
        query: str,
        db: AsyncSession,
        scope: KnowledgeScope,
        top_k: Optional[int] = None,
        doc_type: Optional[str] = None,
        department: Optional[str] = None,
        include_context: bool = True,
        conversation_context: Optional['ConversationContext'] = None,
        force_global: bool = False,
        query_embedding: Optional[list[float]] = None,
    ) -> Dict[str, Any]:
        """
        Complete retrieval pipeline with conversation context awareness and dynamic scoping.
        
        Args:
            query: User's search query
            db: Database session
            scope: The organization and the knowledge bases the asker may draw on
            top_k: Number of final chunks to return
            doc_type: Filter by document type
            department: Filter by department
            include_context: Whether to expand with neighboring chunks
            conversation_context: Conversation context for document scoping
            force_global: Force global search (skip scoping)
            
        Returns:
            Dictionary with retrieved chunks and metadata
        """
        logger.info(f"🔍 Starting retrieval pipeline: query_hash={hash_value(query)}, chars={len(query)}")
        
        # Step 1: Process and enhance query
        logger.info("Step 1: Processing query...")
        processed_query = query_processor.process_query(query)
        
        logger.info(f"  Intent: {processed_query['intent']}")
        logger.info(f"  Complexity: {processed_query['complexity']}")
        
        # Step 2: Apply conversation context - BOOST not FILTER
        boost_documents = []
        use_scoped_search = False
        document_filter_for_boosting = None

        if conversation_context and not force_global:
            logger.info("Step 2: Applying conversation context...")
            
            # Get documents to BOOST (not hard filter)
            document_filter_for_boosting = conversation_context.get_document_filter()
            
            if document_filter_for_boosting:
                boost_documents = document_filter_for_boosting
                use_scoped_search = True
                logger.info(f"  ⬆️ Will boost results from: {boost_documents}")
            else:
                logger.info("  🌐 No document boosting - global search")
        else:
            logger.info("Step 2: Global search (no context or forced)")

        # Step 3: Determine search strategy
        use_semantic = True
        use_keyword = True

        if query_processor.should_use_semantic_only(processed_query):
            logger.info("  Strategy: Semantic only")
            use_keyword = False
        elif query_processor.should_use_keyword_only(processed_query):
            logger.info("  Strategy: Keyword only")
            use_semantic = False
        else:
            logger.info("  Strategy: Hybrid (semantic + keyword)")

        # Step 4: Execute search with dynamic scoping
        initial_top_k = settings.scoped_search_top_k if use_scoped_search else settings.global_search_top_k

        logger.info(f"Step 3: Performing {'scoped' if use_scoped_search else 'global'} hybrid search (k={initial_top_k})...")

        if include_context:
            search_results = await hybrid_search_service.search_with_context_expansion(
                query=query,
                db=db,
                scope=scope,
                top_k=initial_top_k,
                expand_neighbors=True,
                use_semantic=use_semantic,
                use_keyword=use_keyword,
                doc_type=doc_type,
                department=department,
                document_filter=None,  # CRITICAL: No hard filtering
                boost_documents=boost_documents,  # Only boosting
                query_embedding=query_embedding,
            )
        else:
            search_results = await hybrid_search_service.search(
                query=query,
                db=db,
                scope=scope,
                top_k=initial_top_k,
                use_semantic=use_semantic,
                use_keyword=use_keyword,
                doc_type=doc_type,
                department=department,
                document_filter=None,  # CRITICAL: No hard filtering
                boost_documents=boost_documents,  # Only boosting
                query_embedding=query_embedding,
            )

        logger.info(f"  Initial search: {len(search_results)} chunks")

        # Step 5: DYNAMIC EXPANSION - Check if we need global search
        should_expand = False

        if use_scoped_search and conversation_context and settings.enable_dynamic_scope:
            should_expand = conversation_context.should_expand_search(search_results)
            
            if should_expand:
                logger.info("🔄 Scoped search insufficient - performing GLOBAL search...")
                
                global_results = await hybrid_search_service.search(
                    query=query,
                    db=db,
                    scope=scope,
                    top_k=settings.global_search_top_k,
                    use_semantic=use_semantic,
                    use_keyword=use_keyword,
                    doc_type=doc_type,
                    department=department,
                    document_filter=None,
                    boost_documents=[],  # No boosting in global search
                    query_embedding=query_embedding,
                )
                
                logger.info(f"  Global search: {len(global_results)} chunks")
                
                # Merge results: prioritize scoped but include global
                seen_ids = set()
                merged_results = []
                
                # Add scoped results first (boosted)
                for chunk in search_results:
                    chunk_id = chunk.get('chunk_id')
                    if chunk_id and chunk_id not in seen_ids:
                        chunk['source_type'] = 'scoped'
                        merged_results.append(chunk)
                        seen_ids.add(chunk_id)
                
                # Add global results
                for chunk in global_results:
                    chunk_id = chunk.get('chunk_id')
                    if chunk_id and chunk_id not in seen_ids:
                        chunk['source_type'] = 'global'
                        merged_results.append(chunk)
                        seen_ids.add(chunk_id)
                
                search_results = merged_results
                logger.info(f"  Merged results: {len(search_results)} total chunks")

        # Step 6: Rerank every candidate, then select evidence.
        pre_rerank_chunk_ids = [str(chunk.get("chunk_id")) for chunk in search_results]

        # Focused factual questions usually have one evidence-bearing passage;
        # broader procedural/analytical questions get a larger budget.
        broad_intents = {"procedural", "analytical", "compliance"}
        broad = processed_query["complexity"] == "complex" or processed_query["intent"] in broad_intents
        context_chunk_limit = settings.complex_context_chunks if broad else settings.focused_context_chunks
        context_token_budget = settings.complex_context_tokens if broad else settings.focused_context_tokens
        if top_k:
            context_chunk_limit = min(context_chunk_limit, top_k)

        should_rerank = self.rerank_enabled and len(search_results) >= 2
        rerank_started = time.perf_counter()
        if should_rerank:
            # Scoring all candidates costs the same single rerank call and
            # gives every later decision (floor, rescue, confidence) a score.
            scored = await reranking_service.rerank(query=query, chunks=search_results, top_n=len(search_results),
                                                    organization_id=scope.organization_id)
        else:
            scored = [{**chunk, "rerank_degraded": True} for chunk in search_results]
        rerank_degraded = not scored or any(chunk.get("rerank_degraded") for chunk in scored)
        trace = get_current_trace()
        if trace:
            trace.stage_end("rerank", rerank_started,
                            status="degraded" if rerank_degraded else "ok", candidates=len(search_results))

        reranked_results = select_evidence(
            scored,
            query=query,
            degraded=rerank_degraded,
            chunk_cap=context_chunk_limit,
            token_budget=context_token_budget,
        )
        retrieval_confidence = (
            None if rerank_degraded or not scored else float(scored[0].get("rerank_score") or 0.0)
        )
        if rerank_degraded and should_rerank:
            logger.warning("Reranker degraded: selecting by similarity and keyword rank")

        logger.info(f"  After reranking: {len(reranked_results)} chunks")
        
        # Step 7: Assemble final context
        logger.info("Step 5: Assembling context...")
        final_context = self._assemble_context(
            chunks=reranked_results,
            processed_query=processed_query
        )
        
        logger.info(f"✅ Retrieval complete: {len(final_context['chunks'])} chunks, {final_context['total_tokens']} tokens")

        ranking_scores = [
            float(chunk.get("rerank_score", chunk.get("fused_score", 0.0)) or 0.0)
            for chunk in final_context["chunks"]
        ]
        score_summary = {
            "min": min(ranking_scores) if ranking_scores else 0.0,
            "max": max(ranking_scores) if ranking_scores else 0.0,
            "avg": sum(ranking_scores) / len(ranking_scores) if ranking_scores else 0.0,
        }

        trace = get_current_trace()
        if trace:
            trace.set_principal(tenant_id=scope.organization_id)
            trace.set_query(query)
            trace.event(
                "retrieval_completed",
                strategy="hybrid" if (use_semantic and use_keyword) else ("semantic" if use_semantic else "keyword"),
                candidate_k=len(search_results),
                final_k=len(final_context["chunks"]),
                context_tokens=final_context["total_tokens"],
                min_score=score_summary["min"],
                max_score=score_summary["max"],
                avg_score=score_summary["avg"],
            )
        
        return {
            'query': query,
            'processed_query': processed_query,
            'chunks': final_context['chunks'],
            'context_text': final_context['context_text'],
            'total_tokens': final_context['total_tokens'],
            'sources': final_context['sources'],
            'retrieval_metadata': {
                'search_strategy': 'hybrid' if (use_semantic and use_keyword) else ('semantic' if use_semantic else 'keyword'),
                'total_retrieved': len(search_results),
                'after_reranking': len(reranked_results),
                'min_rerank_score': settings.min_rerank_score,
                'final_chunks': len(final_context['chunks']),
                'context_chunk_limit': context_chunk_limit,
                'context_token_budget': context_token_budget,
                'intent': processed_query['intent'],
                'complexity': processed_query['complexity'],
                'used_scoped_search': use_scoped_search,
                'expanded_to_global': should_expand,
                'boosted_documents': boost_documents,
                'search_type': 'global' if should_expand else ('scoped' if use_scoped_search else 'global'),
                'pre_rerank_chunk_ids': pre_rerank_chunk_ids,
                'rerank_degraded': rerank_degraded,
                'score_summary': score_summary,
                # Top cross-encoder score over all candidates: how strongly the
                # corpus supports this question at all (None when degraded).
                'retrieval_confidence': retrieval_confidence,
                'keyword_rescued': any(c.get("retrieval_rescue") for c in reranked_results),
            }
        }
    
    def _safe_get_metadata(self, chunk: Dict[str, Any]) -> dict:
        """
        Safely extract metadata from chunk, handling SQLAlchemy objects.
        
        Args:
            chunk: Chunk dictionary (may contain SQLAlchemy objects)
            
        Returns:
            Plain dictionary with metadata
        """
        metadata = {}
        
        # Try different metadata keys
        for meta_key in ['chunk_metadata', 'metadata', 'doc_metadata']:
            if meta_key in chunk:
                meta_obj = chunk[meta_key]
                
                # Handle different types
                if isinstance(meta_obj, dict):
                    metadata = meta_obj
                    break
                elif hasattr(meta_obj, '__dict__'):
                    # SQLAlchemy object - convert to dict
                    try:
                        metadata = {k: v for k, v in meta_obj.__dict__.items() if not k.startswith('_')}
                        break
                    except Exception as e:
                        logger.debug(f"Could not extract __dict__ from metadata: {e}")
                        pass
                elif hasattr(meta_obj, 'keys') and hasattr(meta_obj, '__getitem__'):
                    # Mapping-like object
                    try:
                        metadata = {k: meta_obj[k] for k in meta_obj.keys()}
                        break
                    except Exception as e:
                        logger.debug(f"Could not extract keys from metadata: {e}")
                        pass
        
        # Fallback: Extract from chunk itself if metadata is empty
        if not metadata:
            metadata = {
                'document_title': chunk.get('document_name') or chunk.get('filename', 'Unknown'),
                'doc_type': chunk.get('doc_type'),
                'department': chunk.get('department'),
            }
        
        return metadata
    
    def _prioritize_chunks(
        self,
        chunks: List[Dict[str, Any]],
        processed_query: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """
        Prioritize chunks based on type and relevance.
        
        Priority order:
        1. Tables (for financial/data queries)
        2. High rerank score chunks
        3. Exact matches
        4. Regular text chunks
        """
        if not chunks:
            return []
        
        intent = processed_query.get('intent', 'general')
        entities = processed_query.get('entities', {})
        has_financial_entities = 'amount' in entities or 'financial' in intent.lower()
        
        def get_priority(chunk: Dict[str, Any]) -> tuple:
            # Higher number = higher priority (sort descending)
            priority = 0
            
            # Boost tables for financial/analytical queries
            chunk_type = chunk.get('chunk_type', 'text')
            if chunk_type == 'table' and (intent in ['financial', 'analytical'] or has_financial_entities):
                priority += 1000
            
            # Use rerank score as primary sort
            rerank_score = chunk.get('rerank_score', chunk.get('fused_score', chunk.get('similarity_score', 0)))
            
            return (priority, rerank_score)
        
        # Sort by priority
        try:
            sorted_chunks = sorted(chunks, key=get_priority, reverse=True)
        except Exception as e:
            logger.warning(f"Error sorting chunks: {e}, returning unsorted")
            sorted_chunks = chunks
        
        return sorted_chunks
    
    def _assemble_context(
        self,
        chunks: List[Dict[str, Any]],
        processed_query: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Assemble final context with intelligent truncation.
        """
        context_parts = []
        total_tokens = 0
        sources = []
        final_chunks = []
        
        if not chunks:
            logger.warning("No chunks to assemble context from")
            return {
                'chunks': [],
                'context_text': '',
                'total_tokens': 0,
                'sources': []
            }
        
        sorted_chunks = self._prioritize_chunks(chunks, processed_query)
        
        # max_tokens = min(self.max_context_tokens, 6000)
        max_tokens = self.max_context_tokens  # use the configured 12,000 — Gemini handles it

        
        seen_chunk_ids: set = set()
        for chunk in sorted_chunks:
            chunk_key = str(chunk.get('chunk_id', chunk.get('id', '')))
            if chunk_key in seen_chunk_ids:
                continue
            chunk_tokens = chunk.get('token_count', 0)
            
            # if chunk_tokens > 800:
            #     chunk['content'] = chunk['content'][:3200]
            #     chunk_tokens = 800

            if chunk_tokens > 1200:
                chunk['content'] = chunk['content'][:4800]
                chunk_tokens = 1200
            
            if total_tokens + chunk_tokens > max_tokens:
                logger.warning(f"Reached token limit ({max_tokens}), stopping context assembly")
                break
            
            # Label the block with the same number as its source entry so
            # citation [n] is unambiguous even when two chunks share a page.
            source_number = len(sources) + 1
            chunk_text = self._format_chunk_for_context(chunk)
            context_parts.append(f"[{source_number}] {chunk_text}")

            chunk_metadata = self._safe_get_metadata(chunk)

            sources.append({
                'document': chunk_metadata.get('document_title', chunk.get('document_name', 'Unknown Document')),
                'document_id': str(chunk.get('document_id')) if chunk.get('document_id') else None,
                'page': chunk.get('page_numbers', [None])[0] if chunk.get('page_numbers') else None,
                'section': chunk.get('section_title'),
                'chunk_id': chunk_key,
                # The cited passage, so readers can verify a claim in place
                # without opening the document. Tenant-scoped like the answer.
                'excerpt': _excerpt(chunk.get('content', '')),
            })
            seen_chunk_ids.add(chunk_key)
            final_chunks.append(chunk)
            total_tokens += chunk_tokens
        
        context_text = "\n\n---\n\n".join(context_parts)
        
        logger.info(f"Assembled context: {len(final_chunks)} chunks, {total_tokens} tokens, {len(sources)} sources")
        
        return {
            'chunks': final_chunks,
            'context_text': context_text,
            'total_tokens': total_tokens,
            'sources': sources
        }
    
    def _format_chunk_for_context(self, chunk: Dict[str, Any]) -> str:
        """
        Format chunk with metadata for LLM context.
        
        Returns:
            Formatted chunk text with source information
        """
        # ✅ Use safe metadata extraction
        chunk_metadata = self._safe_get_metadata(chunk)
        
        # Build header
        header_parts = []
        
        # Try to get document title from multiple sources
        doc_title = (
            chunk_metadata.get('document_title') or 
            chunk_metadata.get('filename') or
            chunk.get('document_name') or 
            chunk.get('filename')
        )
        
        if doc_title:
            header_parts.append(f"Document: {doc_title}")
        
        section_title = chunk.get('section_title')
        if section_title:
            header_parts.append(f"Section: {section_title}")
        
        page_numbers = chunk.get('page_numbers', [])
        if page_numbers and isinstance(page_numbers, list) and len(page_numbers) > 0:
            if len(page_numbers) == 1:
                header_parts.append(f"Page: {page_numbers[0]}")
            else:
                header_parts.append(f"Pages: {page_numbers[0]}-{page_numbers[-1]}")
        
        chunk_type = chunk.get('chunk_type', 'text')
        if chunk_type and chunk_type != 'text':
            header_parts.append(f"Type: {chunk_type.title()}")
        
        # Get content
        content = chunk.get('content', '')
        
        # Format final output
        if header_parts:
            header = " | ".join(header_parts)
            return f"[{header}]\n{content}"
        else:
            return content
    
    async def retrieve_from_document(
        self,
        query: str,
        document_id: str,
        db: AsyncSession,
        scope: KnowledgeScope,
        top_k: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Retrieve from a specific document only.
        Useful for document-specific questions.
        """
        from uuid import UUID
            
        logger.info(f"Retrieving from document {document_id}")
        
        # Process query
        processed_query = query_processor.process_query(query)
        
        # Search within document
        from app.services.embedding.embedding_service import embedding_service
        from app.services.retrieval.vector_search import vector_search_service
        
        query_embedding = await embedding_service.embed_query(
            query, organization_id=scope.organization_id
        )
        
        search_results = await vector_search_service.search_by_document(
            query_embedding=query_embedding,
            document_id=UUID(document_id),
            db=db,
            scope=scope,
            top_k=top_k or settings.retrieval_top_k
        )
        
        # Same evidence rules as the main path: rerank everything, then floor,
        # de-duplicate and budget.
        if self.rerank_enabled and len(search_results) >= 2:
            scored = await reranking_service.rerank(query=query, chunks=search_results, top_n=len(search_results),
                                                    organization_id=scope.organization_id)
        else:
            scored = [{**chunk, "rerank_degraded": True} for chunk in search_results]
        reranked_results = select_evidence(
            scored,
            query=query,
            degraded=not scored or any(chunk.get("rerank_degraded") for chunk in scored),
            chunk_cap=top_k or settings.complex_context_chunks,
            token_budget=settings.complex_context_tokens,
        )
        
        # Assemble context
        final_context = self._assemble_context(
            chunks=reranked_results,
            processed_query=processed_query
        )
        
        return {
            'query': query,
            'document_id': document_id,
            'chunks': final_context['chunks'],
            'context_text': final_context['context_text'],
            'total_tokens': final_context['total_tokens'],
            'sources': final_context['sources']
        }


# Global instance
retrieval_pipeline = RetrievalPipeline()

__all__ = ['RetrievalPipeline', 'retrieval_pipeline']
