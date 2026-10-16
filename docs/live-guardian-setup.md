# Raphael v4.52 Live Guardian — private setup guide

Live Guardian is an optional TikTok LIVE warning assistant. It is **disabled by default**.

## What it does

- Watches TikFinity `chat` and `member` events without feeding chat into Raphael's speech queue.
- Applies deterministic rules configured by the streamer.
- Sends warning 1/3, 2/3 and 3/3 through TikFinity's chatbot route.
- Tracks moderators Raphael has seen recently.
- After a successfully delivered third warning, asks a recently seen moderator to review the viewer and mute them if appropriate.
- If no moderator is confidently present, the escalation remains pending until a moderator appears.
- Raphael never mutes, bans or deletes a viewer itself.
- Failed warning delivery does **not** advance the warning count.

## Required apps

1. TikFinity Desktop App with the TikTok LIVE connection and Chatbot working.
2. Streamer.bot with its WebSocket Server enabled on localhost. The normal default is `127.0.0.1:8080`.

This preview does not implement Streamer.bot WebSocket authentication. Leave **Enforce authentication for all requests** disabled. The bridge is restricted to localhost by Raphael.

## TikFinity setup

In TikFinity:

1. Open the Chatbot settings.
2. Make sure the Chatbot is enabled and your TikTok account is signed in through TikFinity.
3. Enable **Allow Streamer.bot to push messages to TikFinity**.

TikFinity sends chatbot messages using the account connected to its Chatbot, so the streamer remains responsible for the messages posted to TikTok LIVE.

## Streamer.bot action

Create one Streamer.bot action named exactly:

`Raphael TikFinity Chat Message`

Add **Core > C# > Execute C# Code** and use the code copied from Raphael's Guardian page with **Copy Streamer.bot C# Action**.

Raphael calls this action through Streamer.bot's local WebSocket `DoAction` request and supplies a single `message` argument. The C# action forwards that argument to TikFinity using TikFinity's documented Streamer.bot chatbot broadcast.

You can use a different Streamer.bot action name, but the name in Raphael must match exactly.

## Raphael setup

Open **Guardian** in Raphael.

1. Add rules using one rule per line:
   `Rule name :: blocked phrase, another phrase`
2. Add your own TikTok handle and any trusted bots to **Exempt TikTok handles** if desired.
3. Keep repeated-message spam protection enabled unless you intentionally want identical spam ignored.
4. Leave the moderator presence confidence window at its default unless testing shows it needs tuning.
5. Keep outbound messages at **15 seconds or slower**. Raphael enforces 15 seconds as the minimum.
6. Click **Test Bridge**. The status must report the configured Streamer.bot action as ready. Raphael blocks all automatic Guardian chat sends until this verification succeeds.
7. When you are actually LIVE, optionally use **Send LIVE Test Message**. Raphael asks for confirmation because this sends a real TikTok chat message.
8. Only then enable **Allow Raphael to send moderation warnings to my TikTok LIVE chat** and save. Changing the Streamer.bot URL or action name disarms the bridge until **Test Bridge** passes again.

## Session reset

Guardian warnings are stored only in memory, not as permanent viewer history. Raphael deliberately does not reset them on a brief TikFinity disconnect, because a network interruption during one LIVE should not erase the moderation ladder.

At the start of a genuinely new LIVE, use **Reset Session Warnings** on the Guardian page. Restarting Raphael also starts a fresh Guardian session.

## Moderator presence

TikFinity does not provide Raphael with a dependable exact "moderator left the LIVE" signal.

Guardian therefore uses a confidence window:

- a moderator chat/member event marks that moderator as recently present;
- more activity refreshes the timestamp;
- after the configured window, Raphael stops treating them as confidently present;
- a 3/3 escalation waits if no moderator is confidently present.

This is intentionally conservative: Raphael would rather delay an escalation than repeatedly tag someone it has not seen recently.

## Delivery and rate limits

TikFinity warns that TikTok may filter chatbot messages if an account sends too many. Raphael therefore enforces at least **15 seconds between outgoing Guardian messages**.

Warning counts are transactional:

- rule violation detected → warning proposed;
- Streamer.bot/TikFinity delivery succeeds → warning count advances;
- bridge delivery fails → warning count remains unchanged;
- moderator escalation fails → escalation remains pending.

## Private-test checklist

Before v4.52 is considered release-ready, test:

- Guardian disabled: chat causes no outgoing messages.
- Rule violation produces 1/3.
- Same viewer reaches 2/3 and 3/3 only after delivered messages.
- A moderator who comments/joins is shown as active.
- 3/3 with active moderator produces a moderator review request.
- 3/3 without active moderator stays pending.
- Pending escalation is sent when a moderator later appears.
- Exempt handle, broadcaster and moderator are never warned.
- Repeated identical-message spam is detected.
- Closing/reopening Raphael resets session warning counts.
- TikFinity/TTS/follows/gifts/personas/visuals still work normally.

Do not publish v4.52 until owner testing confirms the real TikTok LIVE message path.
