# NYC Activities Planner frontend

The workspace uses React, TypeScript, Vite, Tailwind CSS, and locally customized shadcn/ui components built on Radix. React reads authoritative plans, trip context, and saved profiles from FastAPI. The browser stores the active session ID so it can restore the conversation and its profile association from SQLite.

| Path | Purpose |
| --- | --- |
| `workspace/src/App.tsx` | Workspace state, session restoration, message submission, and swap requests |
| `workspace/src/components/` | Trip setup, chat, Trip context, profiles and Saved memory, execution records, budget, itinerary, pricing, and alternatives |
| `workspace/src/components/ui/` | Shared buttons, inputs, checkboxes, and tabs |
| `workspace/src/lib/` | Typed API client, initial message composition, formatting, and swap consistency checks |
| `workspace/src/styles.css` | Tailwind entry point, design tokens, responsive layout, and motion |
| `workspace/public/licenses/` | Bundled photo credits and font license |
| `legacy/` | Original static frontend |
| `vite.config.ts` | Development proxy and production build configuration |
| `dist/` | Generated production build, ignored by Git |

Trip setup defaults to Guest. Choose or create a shared planner profile before starting a trip to reuse saved information. Saved eligibility is included automatically. The trip checkboxes add eligibility, and a saved starting point applies unless you provide another one. Use **Saved memory** in Trip Setup or the workspace header to review or edit the profile, and **New itinerary** to switch profiles. Saved edits apply to future trips. **Trip context** shows what the current session uses. Deleting a profile removes its saved memory and keeps existing trips and transcripts.

## Develop with hot reload

Follow the [root setup instructions](../README.md#running-the-agent-on-your-computer) through the database load and `npm --prefix frontend ci`. From the repository root, run the backend in one terminal using the project virtual environment.

```bash
.venv/bin/python -m planner.server
```

In PowerShell use `.\.venv\Scripts\python.exe -m planner.server`. Leave the backend running. In a second terminal at the repository root, start Vite.

```bash
npm --prefix frontend run dev
```

Open [http://localhost:5173/](http://localhost:5173/) for frontend hot reload. Vite forwards `/api` and `/legacy` to `http://127.0.0.1:8000`. If FastAPI runs on a different port, set `PLANNER_API_TARGET` in the Vite terminal. Vite reads this from the shell environment, while FastAPI reads the root `.env`.

```bash
PLANNER_API_TARGET=http://127.0.0.1:8001 npm --prefix frontend run dev
```

The PowerShell equivalent is `$env:PLANNER_API_TARGET = "http://127.0.0.1:8001"` followed by `npm --prefix frontend run dev`. Start FastAPI with `--port 8001` for either example.

## Build and serve

```bash
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

The build also runs the TypeScript check. Build before starting FastAPI, or restart it after the first build so it selects `frontend/dist`. FastAPI serves React at [http://127.0.0.1:8000/](http://127.0.0.1:8000/) and the original UI at [http://127.0.0.1:8000/legacy/](http://127.0.0.1:8000/legacy/). If `dist/index.html` is absent when FastAPI starts, the original UI also serves `/`.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| npm reports an unsupported engine | Check `node --version` against the [root prerequisites](../README.md#running-the-agent-on-your-computer), then rerun `npm --prefix frontend ci`. |
| FastAPI opens the legacy UI at `/` | Build the frontend and restart FastAPI. Use the Vite URL while developing. |
| A Vite request to `/api` fails | Open the backend's [health endpoint](http://127.0.0.1:8000/api/health). Start FastAPI if needed and restart Vite after changing `PLANNER_API_TARGET`. Use the URL Vite prints if it chooses a different port. |
| The store is empty or dates have little coverage | Run the staged loader from the [root setup instructions](../README.md#running-the-agent-on-your-computer). Check the snapshot's date range before refreshing online. |
| Chat reports a key, quota, or model error | Check the root `.env` and use the [doctor command](../README.md#running-the-agent-on-your-computer). Keep the key out of frontend environment variables. |
| A session is missing at a different URL | Session IDs are stored per browser origin. Use the same hostname and port to restore an itinerary. |

See the [frontend and API reference](../docs/07-frontend-and-api.md) for request and response formats and current workflow limits.

## Photography and type

- Desktop photo by Kai Pilger. [Brooklyn Bridge at night](https://commons.wikimedia.org/wiki/File:Brooklyn_Bridge_at_night.jpg) · [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)
- Assistant introduction photo by Mike Sinko. [Brooklyn Bridge at blue hour](https://commons.wikimedia.org/wiki/File:Brooklyn_Bridge_at_blue_hour.jpg) · [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/)
- Locally bundled IBM Plex Sans Latin subset under the SIL Open Font License 1.1. [Typeface](https://fontsource.org/fonts/ibm-plex-sans/about)

Both photos are resized, encoded as WebP, and shaded and cropped for display. The production build includes the [photography credits](workspace/public/licenses/NYC-Photography.txt) and the [font license](workspace/public/licenses/IBM-Plex-Sans-OFL.txt).
