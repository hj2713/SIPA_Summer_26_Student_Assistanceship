import hashlib
import json
import re
import uuid
from typing import List

from fastapi import HTTPException, status

from app.repositories import get_db_session
from app.schemas.workflow import (
    WorkflowCreate,
    WorkflowDefinition,
    WorkflowPublish,
    WorkflowRow,
    WorkflowTemplateCreate,
    WorkflowTemplateImport,
    WorkflowTemplateRow,
    WorkflowTemplateUpdate,
    WorkflowUpdate,
    WorkflowValidationResult,
    WorkflowVersionRow,
)
from app.workflows.discretion_builder import compile_workflow_definition
from app.workflows.templates import WORKFLOW_TEMPLATES
from app.workflows.validator import validate_workflow_definition


class WorkflowService:
    SYSTEM_WORKSPACE_ID = "ws_system_templates"

    def __init__(self, db_session_factory=get_db_session):
        self.db_session_factory = db_session_factory
        self._seeded_factory_ids: set[int] = set()

    SEED_TEMPLATE_VERSIONS = {
        "blank": 1,
        "law_delegation_discretion_rank": 4,
        "professor_discretion_prompt_suite": 1,
        "professor_discretion_prompt_suite_detailed": 1,
        "structured_law_summarizer": 1,
    }


    def _parse_definition(self, raw) -> WorkflowDefinition:
        data = json.loads(raw) if isinstance(raw, str) else (raw or {})
        data = compile_workflow_definition(data)
        return WorkflowDefinition.model_validate(data)

    def _normalize_definition(self, definition: WorkflowDefinition | dict) -> WorkflowDefinition:
        payload = definition.model_dump() if isinstance(definition, WorkflowDefinition) else dict(definition or {})
        return WorkflowDefinition.model_validate(compile_workflow_definition(payload))

    def _slugify(self, name: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
        return slug or "workflow_template"

    def _to_row(self, row) -> WorkflowRow:
        return WorkflowRow(
            id=row["id"],
            workspace_id=row["workspace_id"],
            name=row["name"],
            description=row["description"],
            status=row["status"],
            definition=self._parse_definition(row["draft_definition"]),
            revision=row["revision"],
            latest_version=row["latest_version"],
            created_by=row["created_by"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _to_version_row(self, row) -> WorkflowVersionRow:
        return WorkflowVersionRow(
            id=row["id"],
            workflow_id=row["workflow_id"],
            version=row["version"],
            definition=self._parse_definition(row["definition_json"]),
            definition_hash=row["definition_hash"],
            changelog=row["changelog"],
            created_by=row["created_by"],
            created_at=row["created_at"],
        )

    def _to_template_row(self, row) -> WorkflowTemplateRow:
        return WorkflowTemplateRow(
            id=row["id"],
            workspace_id=row["workspace_id"],
            slug=row["slug"],
            name=row["name"],
            description=row["description"],
            category=row["category"],
            status=row["status"],
            definition=self._parse_definition(row["definition_json"]),
            revision=row["revision"],
            created_by=row["created_by"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _get_owned(self, session, workflow_id: str, workspace_id: str):
        row = session.workflows.get_by_id(workflow_id)
        if not row or row["workspace_id"] != workspace_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Coding workflow not found.")
        return row

    def _get_owned_template(self, session, template_id: str, workspace_id: str):
        row = session.workflow_templates.get_by_id(template_id)
        if not row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow template not found.")
        # Allow system templates to be read/inspected by any workspace, or templates owned by this workspace
        if row["workspace_id"] not in (workspace_id, self.SYSTEM_WORKSPACE_ID):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow template not found.")
        return row

    def _unique_slug(self, session, workspace_id: str, base_slug: str) -> str:
        slug = base_slug
        suffix = 2
        while session.workflow_templates.get_by_slug(workspace_id, slug):
            slug = f"{base_slug}_{suffix}"
            suffix += 1
        return slug

    def ensure_seed_templates(self, workspace_id: str | None = None) -> None:
        factory_key = id(self.db_session_factory)
        if factory_key in self._seeded_factory_ids:
            return
        target_ws = self.SYSTEM_WORKSPACE_ID

        seeds = [
            {
                "id": "tpl_blank_000000000001",
                "slug": "blank",
                "name": "Blank Workflow",
                "description": "Start with document input and dashboard output.",
                "category": "System",
                "seed_version": self.SEED_TEMPLATE_VERSIONS["blank"],
                "definition": WORKFLOW_TEMPLATES["blank"](),
            },
            {
                "id": "tpl_delegation_0000000002",
                "slug": "law_delegation_discretion_rank",
                "name": "Law Delegation + Discretion Rank",
                "description": "Project workflow with explicit Law Delegation audit fields and two clean final outputs.",
                "category": "Project",
                "seed_version": self.SEED_TEMPLATE_VERSIONS["law_delegation_discretion_rank"],
                "definition": self._normalize_definition(WORKFLOW_TEMPLATES["law_delegation_discretion_rank"]()).model_dump(),
            },
            {
                "id": "tpl_discretion_0000000003",
                "slug": "professor_discretion_prompt_suite",
                "name": "Standard Discretion Prompt Suite",
                "description": "Multi-step workflow that runs cascade, M9 multiclass, and B3 binary discretion prompts side by side.",
                "category": "Project",
                "seed_version": self.SEED_TEMPLATE_VERSIONS["professor_discretion_prompt_suite"],
                "definition": self._normalize_definition(WORKFLOW_TEMPLATES["professor_discretion_prompt_suite"]()).model_dump(),
            },
            {
                "id": "2055d255-10db-426a-a215-fe6181b36ea7",
                "slug": "professor_discretion_prompt_suite_detailed",
                "name": "Standard Discretion Prompt Suite (Detailed)",
                "description": "Accuracy-oriented multi-step workflow with explicit evidence, constraint, boundary, cascade, M9, and B3 stages.",
                "category": "Project",
                "seed_version": self.SEED_TEMPLATE_VERSIONS["professor_discretion_prompt_suite_detailed"],
                "definition": self._normalize_definition(WORKFLOW_TEMPLATES["professor_discretion_prompt_suite_detailed"]()).model_dump(),
            },
            {
                "id": "tpl_summarizer_0000000005",
                "slug": "structured_law_summarizer",
                "name": "Structured Law Summarizer",
                "description": "Multi-step workflow that digests law documents into high-level purpose, key provisions, statutory constraints, and CQ-Almanac style summaries.",
                "category": "Project",
                "seed_version": self.SEED_TEMPLATE_VERSIONS["structured_law_summarizer"],
                "definition": self._normalize_definition(WORKFLOW_TEMPLATES["structured_law_summarizer"]()).model_dump(),
            },
        ]
        with self.db_session_factory() as session:
            # Ensure target workspace exists in DB
            if not session.workspaces.get_by_id(target_ws):
                try:
                    session.workspaces.create(workspace_id=target_ws, name="System Templates")
                except Exception:
                    pass

            existing_ws_rows = session.workflow_templates.list_by_workspace(target_ws)
            by_slug = {r["slug"]: r for r in existing_ws_rows}
            by_id = {r["id"]: r for r in existing_ws_rows}
            legacy_global_rows = None

            for seed in seeds:
                seed_id = seed.get("id")
                seed_definition = self._normalize_definition(seed["definition"]).model_dump()
                seed_definition.setdefault("metadata", {})["seed_version"] = seed["seed_version"]

                existing_in_ws = by_slug.get(seed["slug"])
                existing_by_id = by_id.get(seed_id) if seed_id else None
                if not existing_by_id and seed_id and not existing_in_ws:
                    existing_by_id = session.workflow_templates.get_by_id(seed_id)

                legacy_global = None
                if not existing_in_ws and not existing_by_id:
                    if legacy_global_rows is None:
                        legacy_global_rows = {r["slug"]: r for r in session.workflow_templates.list_by_workspace("GLOBAL")}
                    legacy_global = legacy_global_rows.get(seed["slug"])

                target_row = existing_in_ws or existing_by_id or legacy_global

                if target_row:
                    # If existing_in_ws exists AND existing_by_id exists and they differ,
                    # remove the duplicate so (workspace_id, slug) won't collide.
                    if existing_in_ws and existing_by_id and existing_in_ws["id"] != existing_by_id["id"]:
                        try:
                            session.workflow_templates.delete(existing_in_ws["id"])
                        except Exception:
                            pass
                        target_row = existing_by_id

                    existing_definition = self._parse_definition(target_row["definition_json"]).model_dump()
                    metadata = existing_definition.get("metadata") or {}
                    seed_is_outdated = metadata.get("seed_version", 1) < seed["seed_version"]
                    definition_changed = json.dumps(existing_definition, sort_keys=True) != json.dumps(seed_definition, sort_keys=True)
                    ws_needs_update = target_row.get("workspace_id") != target_ws

                    if ws_needs_update or seed_is_outdated or definition_changed:
                        session.workflow_templates.update(target_row["id"], {
                            "workspace_id": target_ws,
                            "slug": seed["slug"],
                            "name": seed["name"],
                            "description": seed["description"],
                            "category": seed["category"],
                            "definition_json": json.dumps(seed_definition),
                            "revision": target_row.get("revision", 1) + 1,
                        })
                    continue

                template_id = seed_id or str(uuid.uuid4())
                session.workflow_templates.create(
                    template_id,
                    target_ws,
                    seed["slug"],
                    seed["name"],
                    seed["description"],
                    seed["category"],
                    json.dumps(seed_definition),
                    "system",
                )
        self._seeded_factory_ids.add(factory_key)

    def _resolve_template_definition(self, session, payload: WorkflowCreate, workspace_id: str) -> WorkflowDefinition:
        self.ensure_seed_templates(workspace_id)
        if payload.template_id:
            row = self._get_owned_template(session, payload.template_id, workspace_id)
            return self._parse_definition(row["definition_json"])
        slug = payload.template or "blank"
        row = session.workflow_templates.get_by_slug(workspace_id, slug) or session.workflow_templates.get_by_slug(self.SYSTEM_WORKSPACE_ID, slug)
        if row:
            return self._parse_definition(row["definition_json"])
        if slug in WORKFLOW_TEMPLATES:
            return WorkflowDefinition.model_validate(WORKFLOW_TEMPLATES[slug]())
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow template not found.")

    def create(self, payload: WorkflowCreate, workspace_id: str, user_id: str) -> WorkflowRow:
        workflow_id = str(uuid.uuid4())
        with self.db_session_factory() as session:
            definition = self._normalize_definition(self._resolve_template_definition(session, payload, workspace_id))
            row = session.workflows.create(
                workflow_id,
                workspace_id,
                payload.name.strip(),
                payload.description.strip(),
                json.dumps(definition.model_dump()),
                user_id,
            )
        return self._to_row(row)

    def list_templates(self, workspace_id: str) -> List[WorkflowTemplateRow]:
        self.ensure_seed_templates(workspace_id)
        with self.db_session_factory() as session:
            # 1. Fetch single canonical global system templates
            system_templates = session.workflow_templates.list_by_workspace(self.SYSTEM_WORKSPACE_ID)
            # 2. Fetch workspace-specific custom templates (if any user imported/created one)
            seen_slugs = {row["slug"] for row in system_templates}
            user_templates = []
            if workspace_id and workspace_id != self.SYSTEM_WORKSPACE_ID:
                for row in session.workflow_templates.list_by_workspace(workspace_id):
                    if row["created_by"] != "system" and row["slug"] not in seen_slugs:
                        user_templates.append(row)
            all_templates = system_templates + user_templates
            return [self._to_template_row(row) for row in all_templates]

    def get_template(self, template_id: str, workspace_id: str) -> WorkflowTemplateRow:
        self.ensure_seed_templates(workspace_id)
        with self.db_session_factory() as session:
            return self._to_template_row(self._get_owned_template(session, template_id, workspace_id))

    def get_standard_suite_template(self) -> WorkflowTemplateRow:
        """Fetch the single canonical global Standard Discretion Suite without requiring workspace context."""
        self.ensure_seed_templates(self.SYSTEM_WORKSPACE_ID)
        with self.db_session_factory() as session:
            row = (
                session.workflow_templates.get_by_id("2055d255-10db-426a-a215-fe6181b36ea7")
                or session.workflow_templates.get_by_slug(self.SYSTEM_WORKSPACE_ID, "professor_discretion_prompt_suite_detailed")
                or session.workflow_templates.get_by_slug(self.SYSTEM_WORKSPACE_ID, "professor_discretion_prompt_suite")
            )
            if not row:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Standard suite template not found.")
            return self._to_template_row(row)

    def create_template(self, payload: WorkflowTemplateCreate | WorkflowTemplateImport, workspace_id: str, user_id: str) -> WorkflowTemplateRow:
        normalized_definition = self._normalize_definition(payload.definition)
        issues = validate_workflow_definition(normalized_definition.model_dump())
        errors = [issue for issue in issues if issue.severity == "error"]
        if errors:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"message": "Template definition is invalid.", "issues": [issue.to_dict() for issue in errors]})
        with self.db_session_factory() as session:
            slug = self._unique_slug(session, workspace_id, self._slugify(payload.name))
            row = session.workflow_templates.create(
                str(uuid.uuid4()),
                workspace_id,
                slug,
                payload.name.strip(),
                payload.description.strip(),
                payload.category.strip() or "General",
                json.dumps(normalized_definition.model_dump()),
                user_id,
            )
        return self._to_template_row(row)

    def update_template(self, template_id: str, payload: WorkflowTemplateUpdate, workspace_id: str) -> WorkflowTemplateRow:
        with self.db_session_factory() as session:
            row = self._get_owned_template(session, template_id, workspace_id)
            if row["revision"] != payload.revision:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This template changed in another session. Reload before saving again.")
            updates = {"revision": row["revision"] + 1}
            if payload.name is not None:
                updates["name"] = payload.name.strip()
            if payload.description is not None:
                updates["description"] = payload.description.strip()
            if payload.category is not None:
                updates["category"] = payload.category.strip() or "General"
            if payload.status is not None:
                updates["status"] = payload.status
            if payload.definition is not None:
                normalized_definition = self._normalize_definition(payload.definition)
                issues = validate_workflow_definition(normalized_definition.model_dump())
                errors = [issue for issue in issues if issue.severity == "error"]
                if errors:
                    raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"message": "Template definition is invalid.", "issues": [issue.to_dict() for issue in errors]})
                updates["definition_json"] = json.dumps(normalized_definition.model_dump())
            updated = session.workflow_templates.update(template_id, updates)
        return self._to_template_row(updated)

    def delete_template(self, template_id: str, workspace_id: str) -> None:
        with self.db_session_factory() as session:
            self._get_owned_template(session, template_id, workspace_id)
            session.workflow_templates.delete(template_id)

    def duplicate_template(self, template_id: str, workspace_id: str, user_id: str) -> WorkflowTemplateRow:
        with self.db_session_factory() as session:
            source = self._get_owned_template(session, template_id, workspace_id)
            slug = self._unique_slug(session, workspace_id, self._slugify(f"{source['name']} copy"))
            row = session.workflow_templates.create(
                str(uuid.uuid4()),
                workspace_id,
                slug,
                f"{source['name']} Copy",
                source["description"],
                source["category"],
                source["definition_json"],
                user_id,
            )
        return self._to_template_row(row)

    def list(self, workspace_id: str) -> List[WorkflowRow]:
        with self.db_session_factory() as session:
            return [self._to_row(row) for row in session.workflows.list_by_workspace(workspace_id)]

    def get(self, workflow_id: str, workspace_id: str) -> WorkflowRow:
        with self.db_session_factory() as session:
            return self._to_row(self._get_owned(session, workflow_id, workspace_id))

    def duplicate(self, workflow_id: str, workspace_id: str, user_id: str) -> WorkflowRow:
        with self.db_session_factory() as session:
            source = self._get_owned(session, workflow_id, workspace_id)
            row = session.workflows.create(
                str(uuid.uuid4()),
                workspace_id,
                f"{source['name']} Copy",
                source["description"],
                source["draft_definition"],
                user_id,
            )
        return self._to_row(row)

    def update(self, workflow_id: str, payload: WorkflowUpdate, workspace_id: str) -> WorkflowRow:
        with self.db_session_factory() as session:
            row = self._get_owned(session, workflow_id, workspace_id)
            if row["revision"] != payload.revision:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This workflow changed in another session. Reload before saving again.",
                )
            updates = {"revision": row["revision"] + 1, "status": "draft"}
            if payload.name is not None:
                updates["name"] = payload.name.strip()
            if payload.description is not None:
                updates["description"] = payload.description.strip()
            if payload.definition is not None:
                normalized_definition = self._normalize_definition(payload.definition)
                updates["draft_definition"] = json.dumps(normalized_definition.model_dump())
            updated = session.workflows.update(workflow_id, updates)
        return self._to_row(updated)

    def delete(self, workflow_id: str, workspace_id: str) -> None:
        with self.db_session_factory() as session:
            self._get_owned(session, workflow_id, workspace_id)
            session.workflows.delete(workflow_id)

    def validate(self, workflow_id: str, workspace_id: str) -> WorkflowValidationResult:
        workflow = self.get(workflow_id, workspace_id)
        issues = validate_workflow_definition(self._normalize_definition(workflow.definition).model_dump())
        errors = sum(issue.severity == "error" for issue in issues)
        warnings = sum(issue.severity == "warning" for issue in issues)
        return WorkflowValidationResult(
            valid=errors == 0,
            errors=errors,
            warnings=warnings,
            issues=[issue.to_dict() for issue in issues],
        )

    def publish(self, workflow_id: str, payload: WorkflowPublish, workspace_id: str, user_id: str) -> WorkflowVersionRow:
        validation = self.validate(workflow_id, workspace_id)
        if not validation.valid:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"message": "Fix workflow validation errors before publishing.", "issues": [issue.model_dump() for issue in validation.issues]},
            )
        with self.db_session_factory() as session:
            row = self._get_owned(session, workflow_id, workspace_id)
            definition_json = json.dumps(json.loads(row["draft_definition"]), sort_keys=True, separators=(",", ":"))
            definition_hash = hashlib.sha256(definition_json.encode("utf-8")).hexdigest()
            version = int(row["latest_version"]) + 1
            version_row = session.workflow_versions.create(
                str(uuid.uuid4()),
                workflow_id,
                version,
                definition_json,
                definition_hash,
                payload.changelog.strip(),
                user_id,
            )
            session.workflows.update(workflow_id, {"status": "published", "latest_version": version})
        return self._to_version_row(version_row)

    def list_versions(self, workflow_id: str, workspace_id: str) -> List[WorkflowVersionRow]:
        with self.db_session_factory() as session:
            self._get_owned(session, workflow_id, workspace_id)
            return [self._to_version_row(row) for row in session.workflow_versions.list_by_workflow(workflow_id)]

    def get_version(self, workflow_id: str, version: int, workspace_id: str) -> WorkflowVersionRow:
        with self.db_session_factory() as session:
            self._get_owned(session, workflow_id, workspace_id)
            row = session.workflow_versions.get(workflow_id, version)
            if not row:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow version not found.")
            return self._to_version_row(row)


workflow_service = WorkflowService()
