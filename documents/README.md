# documents/ - what the Ask panel searches (RAG)

FICTIONAL SAMPLE DOCUMENTS - PaperTrail school project. No real people, addresses or companies.

* `<project id>/` - documents for one project (contract, scope, notes). The folder name must be a
  project id from `project_registry.json`; only questions about that project (or "all projects") see them.
* `company/` - company-wide documents (policies, supplier terms). Every scope sees them.
* Formats: `.md`, `.txt` and `.pdf` (text PDFs; scanned images are not read).
  In Markdown, every `## heading` becomes its own searchable section.

The Ask panel also searches the inbox emails, their PDF attachments and the documents filed in
`Projects/`. Add or change a file and the next question re-indexes it.
