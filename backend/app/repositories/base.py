from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

class BaseUserRepository(ABC):
    @abstractmethod
    def get_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def get_by_email(self, email: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def create(self, user_id: str, email: str, password_hash: str, is_admin: int, can_add: int, can_delete: int) -> Dict[str, Any]:
        pass

    @abstractmethod
    def update(self, user_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        pass

    @abstractmethod
    def list_all(self) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def list_by_emails(self, emails: List[str]) -> List[Dict[str, Any]]:
        pass

class BaseWorkspaceRepository(ABC):
    @abstractmethod
    def get_by_id(self, workspace_id: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def get_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def create(self, workspace_id: str, name: str) -> Dict[str, Any]:
        pass

    @abstractmethod
    def list_all(self) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def list_for_user(self, user_email: str) -> List[Dict[str, Any]]:
        pass

class BaseDocumentRepository(ABC):
    @abstractmethod
    def get_by_id(self, doc_id: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def get_by_filename(self, workspace_id: str, filename: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def create(self, doc_id: str, user_id: str, workspace_id: str, filename: str, file_path: str, file_size: int, content_type: str, status: str, content_hash: Optional[str], metadata: str) -> Dict[str, Any]:
        pass

    @abstractmethod
    def update(self, doc_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        pass

    @abstractmethod
    def delete(self, doc_id: str) -> None:
        pass

    @abstractmethod
    def list_by_workspace(self, workspace_id: str) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def count_by_workspace(self, workspace_id: str) -> int:
        pass

    @abstractmethod
    def list_page_by_workspace(self, workspace_id: str, limit: int, offset: int) -> List[Dict[str, Any]]:
        pass

class BaseDocumentChunkRepository(ABC):
    @abstractmethod
    def create_chunks(self, chunks: List[Dict[str, Any]]) -> None:
        pass

    @abstractmethod
    def delete_by_document(self, document_id: str) -> None:
        pass

    @abstractmethod
    def get_chunks_by_document(self, document_id: str) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def similarity_search(self, workspace_id: str, query_embedding: List[float], limit: int, threshold: float, document_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def get_all_chunks_for_workspace(self, workspace_id: str, document_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        pass

class BaseDashboardRepository(ABC):
    @abstractmethod
    def get_by_id(self, dashboard_id: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def create(self, dashboard_id: Any, workspace_id: Optional[str] = None, name: Optional[str] = None, description: Optional[str] = None, prompt: Optional[str] = None, schema: Optional[str] = None, model: Optional[str] = None, dashboard_type: Optional[str] = None, token_limit: Optional[int] = None) -> Dict[str, Any]:
        pass

    @abstractmethod
    def update(self, dashboard_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        pass

    @abstractmethod
    def delete(self, dashboard_id: str) -> None:
        pass

    @abstractmethod
    def list_by_workspace(self, workspace_id: str) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def get_for_workflow(self, workflow_id: str, workflow_source: str, workflow_version: Optional[int] = None) -> Optional[Dict[str, Any]]:
        pass

class BaseDashboardDocumentRepository(ABC):
    @abstractmethod
    def get(self, dashboard_id: str, document_id: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def create_or_update(self, dashboard_id: str, document_id: str, coded_values: str, status: str, error_message: Optional[str] = None, error_type: Optional[str] = None, current_step: int = 0, total_steps: int = 7) -> Dict[str, Any]:
        pass

    @abstractmethod
    def update_status(self, dashboard_id: str, document_id: str, status: str, error_message: Optional[str] = None, error_type: Optional[str] = None) -> None:
        pass

    @abstractmethod
    def update_progress(self, dashboard_id: str, document_id: str, current_step: int, total_steps: int) -> None:
        pass

    @abstractmethod
    def update_coded_values(self, dashboard_id: str, document_id: str, coded_values: str, status: str = "completed") -> None:
        pass

    @abstractmethod
    def update_workflow_result(self, dashboard_id: str, document_id: str, coded_values: str, workflow_trace: str, workflow_context: str, status: str = "completed", error_message: Optional[str] = None, error_type: Optional[str] = None) -> None:
        pass

    @abstractmethod
    def merge_model_coded_values(
        self,
        dashboard_id: str,
        document_id: str,
        model_updates: Dict[str, Any],
        overall_models: Optional[List[str]] = None,
        workflow_trace: Optional[Dict[str, Any] | List[Any]] = None,
        workflow_context: Optional[Dict[str, Any]] = None,
        status_override: Optional[str] = None,
        error_message: Optional[str] = None,
        error_type: Optional[str] = None,
        mark_steps_complete: bool = False,
    ) -> Dict[str, Any]:
        pass

    @abstractmethod
    def get_workflow_result(self, dashboard_id: str, document_id: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def list_by_dashboard(self, dashboard_id: str) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def list_by_dashboard_with_documents(self, dashboard_id: str) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def count_by_dashboard(self, dashboard_id: str) -> int:
        pass

    @abstractmethod
    def list_page_by_dashboard_with_documents(self, dashboard_id: str, limit: int, offset: int) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def list_mapping_by_document_ids(self, workspace_id: str, document_ids: List[str]) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def get_status_counts(self, dashboard_id: str) -> Dict[str, int]:
        pass

    @abstractmethod
    def link_document_if_not_exists(self, dashboard_id: str, document_id: str) -> None:
        pass

    @abstractmethod
    def get_linked_document_ids(self, dashboard_id: str, document_ids: List[str]) -> List[str]:
        pass

    @abstractmethod
    def get_failed_document_ids(self, dashboard_id: str) -> List[str]:
        pass

    @abstractmethod
    def reset_documents_to_pending(self, dashboard_id: str, document_ids: List[str]) -> None:
        pass

    @abstractmethod
    def delete_by_document(self, document_id: str) -> None:
        pass

    @abstractmethod
    def delete_relations(self, dashboard_id: str, document_ids: List[str]) -> None:
        pass

class BaseWorkflowRepository(ABC):
    @abstractmethod
    def get_by_id(self, workflow_id: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def create(self, workflow_id: str, workspace_id: str, name: str, description: str, draft_definition: str, created_by: str) -> Dict[str, Any]:
        pass

    @abstractmethod
    def update(self, workflow_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        pass

    @abstractmethod
    def delete(self, workflow_id: str) -> None:
        pass

    @abstractmethod
    def list_by_workspace(self, workspace_id: str) -> List[Dict[str, Any]]:
        pass

class BaseWorkflowTemplateRepository(ABC):
    @abstractmethod
    def get_by_id(self, template_id: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def get_by_slug(self, workspace_id: str, slug: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def create(self, template_id: str, workspace_id: str, slug: str, name: str, description: str, category: str, definition_json: str, created_by: str, status: str = "active") -> Dict[str, Any]:
        pass

    @abstractmethod
    def update(self, template_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        pass

    @abstractmethod
    def delete(self, template_id: str) -> None:
        pass

    @abstractmethod
    def list_by_workspace(self, workspace_id: str) -> List[Dict[str, Any]]:
        pass

class BaseWorkflowVersionRepository(ABC):
    @abstractmethod
    def create(self, version_id: str, workflow_id: str, version: int, definition_json: str, definition_hash: str, changelog: str, created_by: str) -> Dict[str, Any]:
        pass

    @abstractmethod
    def get(self, workflow_id: str, version: int) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def list_by_workflow(self, workflow_id: str) -> List[Dict[str, Any]]:
        pass

class BaseWorkflowJobRepository(ABC):
    @abstractmethod
    def enqueue(
        self,
        *,
        dedupe_key: str,
        dashboard_id: str,
        document_id: str,
        user_id: str,
        workflow_id: str,
        workspace_id: str,
        source: str,
        version: Optional[int],
        retry_model: Optional[str],
        payload_json: str,
    ) -> Dict[str, Any]:
        pass

    @abstractmethod
    def claim_next(self, worker_id: str, lease_seconds: int = 600) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def heartbeat(self, job_id: str, worker_id: str, lease_seconds: int = 600) -> None:
        pass

    @abstractmethod
    def complete(self, job_id: str, worker_id: str) -> None:
        pass

    @abstractmethod
    def fail(self, job_id: str, worker_id: str, error_message: str) -> None:
        pass

class BaseThreadRepository(ABC):
    @abstractmethod
    def get_by_id(self, thread_id: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def create(self, thread_id: str, user_id: str, title: str, provider: str, provider_thread_id: Optional[str], model: Optional[str], dashboard_id: Optional[str]) -> Dict[str, Any]:
        pass

    @abstractmethod
    def update(self, thread_id: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        pass

    @abstractmethod
    def delete(self, thread_id: str) -> None:
        pass

    @abstractmethod
    def list_by_user(self, user_id: str) -> List[Dict[str, Any]]:
        pass

class BaseMessageRepository(ABC):
    @abstractmethod
    def get_by_id(self, message_id: str) -> Optional[Dict[str, Any]]:
        pass

    @abstractmethod
    def create(self, message_id: str, thread_id: str, user_id: str, role: str, content: str, provider_response_id: Optional[str], tokens_input: Optional[int], tokens_output: Optional[int]) -> Dict[str, Any]:
        pass

    @abstractmethod
    def list_by_thread(self, thread_id: str) -> List[Dict[str, Any]]:
        pass

class BaseLlmUsageLogRepository(ABC):
    @abstractmethod
    def create(self, log_id: str, provider: str, model: str, service: str, campaign_id: Optional[str], thread_id: Optional[str], input_tokens: int, output_tokens: int, calculated_cost: float, user_id: Optional[str] = None, workspace_id: Optional[str] = None, key_level_used: str = "system") -> None:
        pass

    @abstractmethod
    def get_usage_stats(self, timeframe: str, campaign_id: Optional[str] = None, thread_id: Optional[str] = None, user_id: Optional[str] = None, workspace_id: Optional[str] = None, scope: Optional[str] = None) -> Dict[str, Any]:
        pass

class BaseUnitOfWork(ABC):
    @property
    @abstractmethod
    def users(self) -> BaseUserRepository:
        pass

    @property
    @abstractmethod
    def workspaces(self) -> BaseWorkspaceRepository:
        pass

    @property
    @abstractmethod
    def documents(self) -> BaseDocumentRepository:
        pass

    @property
    @abstractmethod
    def chunks(self) -> BaseDocumentChunkRepository:
        pass

    @property
    @abstractmethod
    def dashboards(self) -> BaseDashboardRepository:
        pass

    @property
    @abstractmethod
    def dashboard_documents(self) -> BaseDashboardDocumentRepository:
        pass

    @property
    @abstractmethod
    def workflows(self) -> BaseWorkflowRepository:
        pass

    @property
    @abstractmethod
    def workflow_versions(self) -> BaseWorkflowVersionRepository:
        pass

    @property
    @abstractmethod
    def workflow_templates(self) -> BaseWorkflowTemplateRepository:
        pass

    @property
    @abstractmethod
    def workflow_jobs(self) -> BaseWorkflowJobRepository:
        pass

    @property
    @abstractmethod
    def threads(self) -> BaseThreadRepository:
        pass

    @property
    @abstractmethod
    def messages(self) -> BaseMessageRepository:
        pass

    @property
    @abstractmethod
    def usage_logs(self) -> BaseLlmUsageLogRepository:
        pass

    @abstractmethod
    def commit(self) -> None:
        pass

    @abstractmethod
    def rollback(self) -> None:
        pass

    @abstractmethod
    def close(self) -> None:
        pass

    def __enter__(self) -> "BaseUnitOfWork":
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        try:
            if exc_type is not None:
                self.rollback()
            else:
                self.commit()
        finally:
            self.close()
