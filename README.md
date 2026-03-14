# Hob Hup — MCP Server

> *The local developer. The project architect. The machine that ships.*

**10 tools. File system + Shell + Projects + GitHub + System.**

Part of the **Hob** series. Built for diegetic AI workspaces.

---

## Tools

| Tool | Actions | Domain |
|------|---------|--------|
| `fs` | read write edit delete move info list mkdir | Local files & dirs |
| `shell` | exec start read write kill list | Shell & process sessions |
| `search` | name / content / both | File search |
| `project` | init read update list | Spec-driven project blueprints |
| `task` | create read update list | Task tracking |
| `repo` | create list get delete log | GitHub repos |
| `repo_file` | read write delete | Files inside GitHub repos |
| `issue` | create list get update close | GitHub issues |
| `branch_pr` | create_branch list_branches create_pr list_prs merge_pr | Branches & PRs |
| `sysinfo` | *(single call)* | CPU / memory / disk / processes |

---

## Setup

```
pip install -r requirements.txt
```

Copy `.env.example` → `.env`, fill in your GitHub PAT.

**GitHub PAT scopes:** `repo` (+ `delete_repo` if you want `repo delete`)

Generate at: https://github.com/settings/tokens

---

## Claude Desktop

```json
"hob_hup": {
  "command": "C:\\c\\apps\\servers\\hob_hup_mcp\\venv\\Scripts\\python.exe",
  "args": ["C:\\c\\apps\\servers\\hob_hup_mcp\\server.py"]
}
```

## Letta

Register as stdio MCP server pointing to `server.py` with the venv Python.

---

## Project Structure

```
hob_hup_mcp/
├── server.py         ← single-file server (all 10 tools)
├── .env              ← your secrets (gitignored)
├── .env.example
├── requirements.txt
└── README.md
```

Project data lives in `.hob/` inside each project root:

```
your-project/
└── .hob/
    ├── hob_hup.json      ← manifest + task list
    ├── requirements.md
    ├── design.md
    └── tasks.md
```

---

*Hob* — a crafting surface. *Hup* — a command to move. Part of **Penedi**.
