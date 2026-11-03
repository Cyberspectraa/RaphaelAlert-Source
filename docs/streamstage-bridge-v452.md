# StreamStage compatibility bridge (v4.52 private work)

Raphael keeps its existing TikFinity UI and alert pipeline. StreamStage is auto-detected on localhost and, when present, is used as the transport behind that existing bridge. If StreamStage is not running, Raphael falls back to the original TikFinity WebSocket.

## Raphael-side behavior

- StreamStage is probed at `http://127.0.0.1:7788/api/health`.
- The health response must identify `app: "StreamStage"`.
- Raphael then listens to `http://127.0.0.1:7788/api/events` as Server-Sent Events (SSE).
- Raphael still displays statuses such as `TikFinity: ONLINE`; there is intentionally no second UI selector.
- The existing TikFinity WebSocket at `ws://127.0.0.1:21213/` remains the fallback when StreamStage is unavailable.
- StreamStage is localhost-only. Raphael never reads StreamStage settings files, browser sessions, cookies, or TikTok credentials.

## StreamStage-side requirement for full parity

Current StreamStage already exposes `/api/health` and `/api/events`, but its SSE stream does not currently publish all raw TikTok LIVE events Raphael needs.

For 100% Raphael alert parity, StreamStage should publish the following LIVE events to its existing SSE clients:

- `follow`
- `gift`
- `member`
- `roomUser` (or `room_user`) for viewer-count updates

The cleanest generic format is:

```
event: live-event
data: {"event":"gift","data":{...raw TikTok connector event...}}
```

Equivalent direct SSE event names are also accepted:

```
event: gift
data: {...raw TikTok connector event...}
```

Raphael accepts wrapper names `live-event`, `streamstage-live-event`, or `raphael-live-event`.

## Why raw structured events are required

Do not make Raphael scrape StreamStage activity strings such as `@viewer sent Rose`. Text scraping would be fragile, lose gift streak/user metadata, and risk replaying old activity after reconnects.

StreamStage should publish each raw event once at the moment its TikTok connector receives it.

## Recommended StreamStage wiring

When StreamStage receives connector events, publish the original event payload before or alongside its existing internal handling:

```js
connection.on(WebcastEvent?.GIFT || 'gift', data => {
  publish('live-event', { event: 'gift', data });
  // existing StreamStage gift handling...
});
```

Add equivalent handlers for follow, member and room-user/viewer-count events. Existing StreamStage behavior can remain unchanged; this is only a structured local integration feed.

## Event expectations

Raphael intentionally reuses the same parser it already uses for TikFinity. Therefore raw TikTok connector event objects are preferred over a second custom schema.

For gifts, keep fields such as user identity, gift name/details, gift type, repeat count and repeat-end metadata.

For follows, keep the user identity fields.

For member events, keep moderator flags and member/viewer count when available.

For room-user events, include one of: `viewerCount`, `viewer_count`, `memberCount`, `member_count`, or `viewers`.

## Release rule

Do not publish Raphael v4.52 as complete StreamStage support until a real LIVE confirms at least:

1. Raphael auto-detects StreamStage and still shows TikFinity as connected.
2. A real follow reaches Raphael exactly once.
3. A real gift reaches Raphael exactly once and gift batching/streak handling remains correct.
4. Moderator join behavior still works.
5. Live viewer count reaches Auto Preset.
6. Closing StreamStage makes Raphael retry/fall back without hanging.
7. Original TikFinity still works when StreamStage is not running.
