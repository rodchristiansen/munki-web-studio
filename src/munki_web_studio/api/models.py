"""Response shapes. These define the OpenAPI schema the browser client is built from."""

from typing import Any

from pydantic import BaseModel, Field


class Diagnostic(BaseModel):
    message: str
    line: int | None = None
    column: int | None = None


class ObjectSummary(BaseModel):
    path: str = Field(description="Relative path; the object's identity in the repository")
    kind: str
    format: str | None
    status: str = Field(description="ok, or invalid when the file could not be read")
    revision: str
    name: str | None
    version: str | None
    display_name: str | None
    category: str | None
    catalogs: list[str]
    diagnostic: Diagnostic | None = None


class PackageVersion(BaseModel):
    version: str | None
    path: str
    catalogs: list[str]
    status: str
    installer_type: str | None = None


class Package(BaseModel):
    name: str
    display_name: str | None
    category: str | None
    versions: list[PackageVersion]


class PackagePage(BaseModel):
    items: list[Package]
    total: int
    limit: int
    offset: int


class ObjectPage(BaseModel):
    items: list[ObjectSummary]
    total: int
    limit: int
    offset: int


class ObjectDetail(ObjectSummary):
    data: Any = Field(
        default=None,
        description="The file's contents as tagged JSON (see tagged.py); null when invalid",
    )


class RecentChange(BaseModel):
    path: str
    at: str = Field(description="When the scan that found it finished")


class ScanSummary(BaseModel):
    started_at: str
    finished_at: str
    files: int
    read: int = 0
    removed: int = 0
    changed: list[str] = Field(
        default_factory=lambda: [], description="Paths read or removed by this scan"
    )
    recent_changes: list[RecentChange] = Field(
        default_factory=lambda: [],
        description="The latest changes from this and earlier scans, newest first",
    )


class RepositoryInfo(BaseModel):
    id: str
    name: str
    writable: bool
    live: bool = Field(default=False, description="Saving here changes what clients see at once")
    last_scan: ScanSummary | None


class ReferenceInfo(BaseModel):
    source: str = Field(description="Path of the object that holds the reference")
    field: str
    target: str
    condition: str | None


class ValidationIssue(BaseModel):
    severity: str = Field(description="error or warning")
    code: str
    path: str
    message: str
    field: str | None = None
    target: str | None = None


class ValidationReport(BaseModel):
    errors: int
    warnings: int
    issues: list[ValidationIssue]


class ConditionInfo(BaseModel):
    text: str
    rule: str | None = Field(
        description="The condition as a readable sentence; null when it does not parse"
    )
    error: str | None
    column: int | None
    facts: list[str]
    unknown_facts: list[str]


class ManifestItem(BaseModel):
    name: str
    package: str | None = Field(description="The package this item resolves to; null when missing")


class ManifestSection(BaseModel):
    field: str
    items: list[ManifestItem]


class IncludedManifest(BaseModel):
    name: str
    path: str | None = Field(description="Path of the included manifest; null when missing")


class ConditionalBlock(BaseModel):
    condition: ConditionInfo | None
    includes: list[IncludedManifest]
    sections: list[ManifestSection]


class ManifestView(BaseModel):
    path: str
    name: str
    revision: str
    status: str
    diagnostic: Diagnostic | None
    catalogs: list[str]
    includes: list[IncludedManifest]
    sections: list[ManifestSection]
    conditional: list[ConditionalBlock]
    included_by: list[str]
    issues: list[ValidationIssue]
