# Phase 7: indexing time by repository size

Measured on 1 January 2027 on GitHub's `ubuntu-latest` machines for public repositories. Each project's latest commit was indexed once, with no saved graph.

| Project | Code files | Code | Time | Most memory in one process |
|---|---|---|---|---|
| encode/httpx | 60 | 0.6 MB | 8 s | 0.2 GB |
| encode/django-rest-framework | 163 | 1.8 MB | 21 s | 0.3 GB |
| scrapy/scrapy | 557 | 4.0 MB | 52 s | 0.5 GB |
| TanStack/query | 2,397 | 8.2 MB | 40 s | 1.5 GB |
| excalidraw/excalidraw | 859 | 10.4 MB | 23 s | 1.2 GB |
| django/django | 3,054 | 21.1 MB | 202 s | 2.0 GB |

Python took 10 to 15 seconds for each megabyte of code, and TypeScript 2 to 5.

**The limit is 25 MB of code.** A pull request needs two graphs if the base commit's isn't saved: at the slowest rate about 12 of the job's 15 minutes. The analysis also stops itself after 12 minutes, so the pull request still gets a notice.

**What this doesn't show:** each project was measured once, and only indexing. GitHub's machines for private repositories may be slower. Nothing above 21 MB was measured.

To repeat: in a workflow, run `action/scripts/install.sh`, then `git clone --bare --depth 1` a project, and time `changeripple index` on it.
