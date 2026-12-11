"""
API endpoints module.
"""
from app.api.endpoints import (
    health,
    auth,
    documents,
    chat,
    search,
    admin,
    document_editor,
    customization,
    platform,
    ai_settings,
    conversations,
    tenant_admin,
    support_access,
)

__all__ = [
    'health',
    'auth',
    'documents',
    'chat',
    'search',
    'admin',
    'document_editor',
    'customization',
    'platform',
    'ai_settings',
    'conversations',
    'tenant_admin',
    'support_access',
]