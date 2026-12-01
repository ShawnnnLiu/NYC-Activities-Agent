# NYC Activities Planner workspace

The React and TypeScript source lives in `workspace/`. Vite builds it into `dist/`. The design tokens live in `workspace/src/styles.css`, and the shadcn/ui components use Tailwind and Radix.

## Develop locally

Use Node 22.12 or later in the 22.x series, or Node 24 or later. Follow the [repository setup](../README.md#running-the-agent-on-your-computer) to install the Python requirements, configure your Gemini key in the root `.env`, and load the SQLite store. Activate the Python environment before running the server commands below.

From the repository root, start FastAPI in one terminal:

```sh
python -m planner.server
```

In a second terminal:

```sh
npm --prefix frontend ci
npm --prefix frontend run dev
```

Open http://localhost:5173. Vite proxies `/api` and `/legacy/` to FastAPI on port 8000. Set `PLANNER_API_TARGET` when running the Vite command if FastAPI uses a different origin.

## Build and serve

```sh
npm --prefix frontend ci
npm --prefix frontend run build
python -m planner.server
```

Open http://127.0.0.1:8000. Build before starting FastAPI, or restart FastAPI after your first build. The original UI is available at `/legacy/`. Without a build, FastAPI also serves it at `/`. For a standalone TypeScript check, run `npm --prefix frontend run typecheck`.

## How session data flows

The optional trip presets compose the first user message. The chat, constraints summary, budget, and itinerary read the existing FastAPI responses. The browser stores only the active session ID in local storage. Workspace controls and local drafts belong to the current browser view. Completed-turn logs use the events returned by FastAPI.

Open **Alternatives** below an itinerary stop to see the backend’s choices, including any reason a choice is blocked. Where the backend returns a comparison, the workspace shows admission and fare changes, their combined effect on the itinerary total when known, and the travel-time change. A swap uses the displayed plan version and updates the itinerary and budget from the server’s response after validation. React adapts the assistant’s canned swap instruction to point to these controls at display time. The API response and stored conversation retain the original wording.

## Photography and type

- The desktop uses [Brooklyn Bridge at night](https://commons.wikimedia.org/wiki/File:Brooklyn_Bridge_at_night.jpg) by Kai Pilger under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
- The Assistant introduction uses [Brooklyn Bridge at blue hour](https://commons.wikimedia.org/wiki/File:Brooklyn_Bridge_at_blue_hour.jpg) by Mike Sinko under [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/).
- The locally bundled Latin subset of [IBM Plex Sans](https://fontsource.org/fonts/ibm-plex-sans/about) is distributed under the SIL Open Font License 1.1.

Both photos are resized and encoded as WebP. CSS handles the crop and contrast overlay. Copies of the credits and font license ship in `workspace/public/licenses/`.
