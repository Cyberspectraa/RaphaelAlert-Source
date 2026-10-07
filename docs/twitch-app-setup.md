# Raphael Twitch setup

Raphael can connect Twitch alongside TikFinity inside the existing application. It uses Twitch's browser-assisted device-code flow and does not require a separate local web server or a Twitch client secret.

## 1. Register the Twitch application

1. Sign in to the Twitch Developer Console with the Twitch account you control.
2. Register a dedicated application, for example `Raphael Twitch Alerts`.
3. Use the **Public** client type.
4. If the console requires an OAuth redirect URL, `http://localhost:3000` may be used as a registration placeholder. Raphael's device-code flow does not listen on that address.
5. Copy the application's **Client ID**.

The Client ID is public application identification. Do not commit or share a client secret, access token, refresh token, device/activation code, password or two-factor code.

Store only the public Client ID in:

`config/twitch_public_client.json`

Example:

`{"client_id":"YOUR_PUBLIC_CLIENT_ID"}`

When no Client ID is configured, the Twitch tab intentionally reports that setup is required and sign-in stays unavailable.

## 2. Sign in from Raphael

1. Open Raphael's **Twitch** tab.
2. Choose **Sign in**.
3. Raphael opens Twitch's activation page and shows a short device code.
4. Enter that code on Twitch and review the requested permissions before approving them.
5. Return to Raphael and wait for the Twitch status to show the authenticated EventSub connection.

Raphael stores the resulting credentials encrypted for the current Windows user. Do not copy `twitch_oauth.dpapi` to another account or upload it to GitHub/chat.

A Twitch connection problem must not prevent TikFinity from continuing to work.

## 3. Alert categories

Twitch alert categories can be enabled independently. Current supported event handling includes follows, subscriptions, gifted subscriptions, incoming raids and Cheers/Bits.

Use Raphael's local test controls to check speech, queueing and visuals without pretending that a local test proves live Twitch delivery.

Viewer-entered Cheer text is not intended to be spoken.

## 4. Channel-point rewards

Channel-point support depends on Twitch account/channel eligibility and available rewards.

1. Refresh reward discovery from the Twitch tab.
2. Leave newly discovered rewards disabled by default.
3. Explicitly enable only the reward IDs you want Raphael to announce.
4. Raphael announces the user and reward title, not arbitrary viewer-entered reward text.
5. If reward discovery fails, reward announcements should remain safely disabled without deleting the saved choices.

## 5. Safe testing and troubleshooting

- Test Twitch/TikFinity, audio routing, persona speech and the visual overlay before using a new build during a live stream.
- Local alert buttons exercise Raphael's internal pipeline but are not proof that a genuine Twitch event reached EventSub.
- Do not spend money on Bits or subscriptions only to test the software unless you independently choose to.
- Never disable antivirus to make a candidate run. Investigate any detection instead.
- When reporting a problem, do not include OAuth/device codes, tokens, encrypted credential files or screenshots containing secrets.
- If only some Twitch subscriptions become active, use the status/diagnostic information in Raphael without exposing credentials.

Release testing and publication are documented separately in `docs/approved-release-setup.md`.
