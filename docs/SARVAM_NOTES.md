# Sarvam notes

Collected from docs.sarvam.ai on 25 December 2026. Re-check anything that fails.

## Connect Claude Code to Voice Agents
Sarvam hosts an MCP server (a connection that lets Claude Code use Sarvam's tools) for building agents, numbers and calls.

```
claude mcp add --transport http sarvam-voice-agents https://mcp.sarvam.ai/voice-agents
```

Then run `/mcp` in Claude Code, choose `sarvam-voice-agents`, and sign in. Page: https://docs.sarvam.ai/voice-agents/mcp

## Model APIs: base https://api.sarvam.ai
Header: `api-subscription-key: <SARVAM_API_KEY>`

| Job | Call | Notes |
|---|---|---|
| Understand text | `POST /v1/chat/completions`, model `sarvam-105b` | `reasoning_effort: null` turns thinking off |
| Speak | `POST /text-to-speech`, model `bulbul:v4-flash` | Marathi voices include `nilesh_mr_conversation`, `ishita_mr_conversational`. Returns base64 audio |
| Decide | `POST /v2/systemone`, model `sarvam-prism` | Below |
| Speech to text | model `saaras:v4` | Up to 50 `keyterms`, useful for family names |

Prism request:

```json
{
  "model": "sarvam-prism",
  "state": {"told": "Ramesh comes at 11 tomorrow", "asked": "What time is he coming?", "reply": "Ho ho, theek aahe"},
  "questions": {
    "result": {
      "type": "choice",
      "instructions": "Does the reply show the parent understood what they were told?",
      "criteria": {
        "understood": "The reply repeats or correctly uses the key detail",
        "unclear": "The reply only agrees, is vague, or gets the detail wrong",
        "needs_child": "The parent is upset, unwell, or asks for their child"
      }
    }
  }
}
```

Read `answers.result.choice` and `answers.result.probabilities`. Do not send `temperature`, `max_tokens` or `stream`; Prism rejects them.

## Voice Agents
- Build and test an agent in the browser first. The test agent needs no phone number.
- **Phone number:** renting one from Sarvam needs KYC approval before you can buy. Start this first. Path: Deploy > Phone Numbers > Add Connection > Rent from Sarvam.
- **Cost:** Rs 3.50 a minute, rounded up to whole minutes. Number rental Rs 59 per 30 days. Forwarding Rs 0.40 per 30 seconds.
- **Answering calls:** create an inbound deployment that links the number to the agent. It can send a webhook when a call ends.
- **Making a call:** `POST https://apps.sarvam.ai/api/outbounds/v1/orgs/{org_id}/workspaces/{workspace_id}/outbounds` with header `X-API-Key`. Body needs `app_config` (`app_id`, `app_version`, `connection_config` with `connection_id` and `agent_phone_number`) and `user_config` (`user_phone_number`). `webhook_config` is optional. Page: https://docs.sarvam.ai/voice-agents/api/instant-outbound/create
- **Result webhook:** includes `attempt_id` and `status`: `connected`, `no_answer`, `busy` or `failed`.
- **Tools:** HTTP calls that can run at the start, during, or at the end of a call. Wait time up to 30 seconds. The caller's number is available as User Identifier.
- **Call transfer:** connects a live call to another number. Supported for numbers rented from Sarvam.

The voice agents key is separate from the model key: create it in the Voice Agents workspace settings.

## Not verified yet
- Whether the 1,000 hackathon credits cover Voice Agents and number rental
- How long KYC takes
- Whether a call can play our own recording. If not, Bulbul says "Message from your son"
- Whether a transfer can join the child to a call the agent started with a vendor
- The exact field for passing variables into an outbound call. Check the create page
