# ResolveAI Frontend

Interface for ResolveAI, built with Next.js 15 (App Router), TypeScript and Tailwind CSS.
It talks to the FastAPI backend in `../backend`; there are no extra UI libraries.

## Setup

The API must be running (see the root README: `python run_api.py`), then:

```bash
npm install
copy .env.local.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```

Open `http://localhost:3000`. The API allows this origin through `CORS_ORIGINS` (default
`http://localhost:3000`); if you open the site from another address, add it there.

## Pages

| Page | Who | What |
| --- | --- | --- |
| `/login`, `/register` | everyone | Sign in; create a personal account or register a company |
| `/chat` | signed-in users | Pick a company from a searchable dropdown, ask questions, sources and thumbs up/down, conversation history |
| `/company` | company staff (or anyone, to register one) | Upload documents or FAQ CSVs, see their status, reindex, delete |
| `/admin` | superadmins | Usage numbers per company (documents, chunks, staff, users, conversations, feedback), search, approve/reject registrations, delete a company with all its data |

A company registered from the UI only needs a name and a language: its ID is generated from the name.
It is **waiting for approval** until a superadmin approves it in `/admin`:
until then it is not listed in the chat and cannot upload documents.

## Notes

- The access token is kept in `localStorage` (simple for this version). For production, move it to an
  httpOnly cookie through a Next.js proxy.
- Route guards (`RequireAuth`) are only a navigation convenience: permissions are enforced by the API.

## Scripts

- `npm run dev` - start development server
- `npm run build` - production build
- `npm run start` - run production server
- `npm run lint` - lint source code
- `npm run typecheck` - run TypeScript checks
