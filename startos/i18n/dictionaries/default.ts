export const DEFAULT_LANG = 'en_US'

const dict = {
  'Allow the analytics consent prompt': 0,
  'Off: VoiceStudio sends no usage analytics and no automatic failure reports. On: the web UI asks for your consent to each, and sends content-free data only if you answer yes.': 1,
  'Usage Analytics': 2,
  'Choose whether VoiceStudio may ask for consent to send anonymous usage analytics and failure reports. Off by default.': 3,
  'Use 32 to 128 letters, digits, underscores or hyphens.': 4,
  'Replace the key. VoiceStudio restarts. Update every agent and app outside StartOS; services on this server pick up the new key when they restart.': 5,
  'API Key': 6,
  'Set a key for the web UI, REST API and MCP server. Copy it from the masked input before saving; the result contains no key.': 7,
  'API key saved. Use the key you copied before saving. This result contains no credential. Update external clients and restart dependent services.': 8,
  'Connect AI Agents': 9,
  'Public settings templates for Claude Code, Codex, Hermes Agent, OpenClaw and OpenAI-compatible apps. Insert your key privately.': 10,
  'VoiceStudio has no reachable address yet. Start the service, then run this action again.': 11,
  'MCP endpoint': 12,
  'OpenAI-compatible base URL': 13,
  "These public templates contain only YOUR_VOICESTUDIO_API_KEY placeholders. Insert the key privately in your client, never in chat or logs. Agents on another computer must trust this server's root certificate (for Node-based agents, set NODE_EXTRA_CA_CERTS).": 14,
  'Web UI': 15,
  'The VoiceStudio studio for your browser. Log in with the key from the API Key action.': 16,
  'REST API': 17,
  'Native and OpenAI-compatible speech API. Append /v1 for OpenAI clients. Send the API key as a bearer token.': 18,
  'MCP Server': 19,
  'Model Context Protocol endpoint (streamable HTTP) for Claude Code, Codex, Hermes Agent, OpenClaw and other MCP clients. Send the API key as a bearer token.': 20,
  'The API key is missing. Run the API Key action.': 21,
  VoiceStudio: 22,
  'VoiceStudio is ready': 23,
  'VoiceStudio is not responding': 24,
  'VoiceStudio is starting': 25,
  'VoiceStudio failed to start': 26,
  'Copy this proposed key before saving, or enter your own. Saving replaces the installed key. The installed key is never shown or prefilled.': 27,
} as const

/**
 * Plumbing. DO NOT EDIT.
 */
export type I18nKey = keyof typeof dict
export type LangDict = Record<(typeof dict)[I18nKey], string>
export default dict
