/**
 * Metered usage as app.services.tenancy.metering.summary returns it. The
 * tenant view (scope "own_keys") hides the cost of Novera's own models;
 * platform staff (scope "all") see every estimated cost. Invented figures.
 */
const TODAY = '2026-11-20';

export function consumption(days: number, scope: 'all' | 'own_keys') {
  const all = scope === 'all';
  const since = new Date(Date.parse(TODAY) - (days - 1) * 86_400_000);
  const daily = Array.from({ length: days }, (_, i) => {
    const day = new Date(since.getTime() + i * 86_400_000).toISOString().slice(0, 10);
    // A quiet weekend every seventh day, so the chart has shape.
    const tokens = i % 7 === 5 ? 0 : 18_000 + ((i * 7919) % 23_000);
    return { day, tokens, requests: tokens ? 40 + (i % 9) * 6 : 0 };
  });
  const features = [
    { feature: 'answers', calls: 412, prompt_tokens: 690_400, completion_tokens: 98_200, own_key_calls: 0, cost_usd: all ? 1.84 : null },
    { feature: 'assistant', calls: 380, prompt_tokens: 61_000, completion_tokens: 9_400, own_key_calls: 0, cost_usd: all ? 0.07 : null },
    // Embeddings run with the organization's own provider key: its admins see that cost.
    { feature: 'document_embeddings', calls: 96, prompt_tokens: 210_000, completion_tokens: 0, own_key_calls: 96, cost_usd: 0.03 },
    { feature: 'query_embeddings', calls: 412, prompt_tokens: 8_300, completion_tokens: 0, own_key_calls: 412, cost_usd: 0.0012 },
    { feature: 'reranking', calls: 412, prompt_tokens: 0, completion_tokens: 0, own_key_calls: 0, cost_usd: all ? 0 : null },
  ];
  const tokens = features.reduce((n, f) => n + f.prompt_tokens + f.completion_tokens, 0);
  const cost = features.reduce((n, f) => n + (f.cost_usd ?? 0), 0);
  return {
    days,
    since: since.toISOString().slice(0, 10),
    features,
    requests: { chat_requests: 412, upload_requests: 31, api_requests: 2_904, voice_requests: 0, export_requests: 2 },
    daily,
    tokens,
    cost_usd: Math.round(cost * 10_000) / 10_000,
    unpriced_calls: all ? 412 : 0,
    cost_scope: scope,
  };
}
