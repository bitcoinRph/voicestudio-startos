## Documentation

- [VoiceStudio README](https://github.com/debpalash/VoiceStudio/blob/main/README.md): what each studio does and which engines it supports.
- [MCP server guide](https://github.com/debpalash/VoiceStudio/blob/main/docs/mcp.md): the agent tools, per-agent voices and output modes.
- [API authentication](https://github.com/debpalash/VoiceStudio/blob/main/docs/api-auth.md): how the API key, sessions and the OpenAI-compatible API work.
- [Downloading models](https://github.com/debpalash/VoiceStudio/blob/main/docs/downloading-models.md): model sizes, mirrors and the Hugging Face token.

## What you get on StartOS

- **Web UI**: the full studio for voice cloning, voice design, dubbing, transcription and narration.
- **REST API**: VoiceStudio's own API, plus an OpenAI-compatible speech and transcription API under `/v1`.
- **MCP Server**: tools for AI agents to speak, clone and design voices, and transcribe audio.
- A generated **API key** protects all three. Other services on this server, such as HyperFrames, use the same key automatically.

Voices, projects, dubs and history are in your backups. Downloaded models are not: after a restore, VoiceStudio downloads them again when you first use them.

## Getting set up

1. In the trusted StartOS UI, open **Actions → API Key**. Copy the proposed key from the masked input **before saving**, or enter your own strong key (32–128 letters, digits, underscores or hyphens). Save to replace the bootstrap key. The result contains no key. Opening or cancelling the form does not change the installed key.
2. Open the **Web UI** interface and paste the key when VoiceStudio asks for it.
3. Follow the first-run setup in the Web UI to download a voice model. While VoiceStudio starts, its health check shows the startup step. The first model is several GB, so the download can take some time.
4. Before you use VoiceStudio for business, read the licence that the Web UI shows for each model. Some models allow only non-commercial use. You accept each licence yourself in the Web UI.

## Fast speech on a CPU: PocketTTS

This package includes PocketTTS, a speech engine made for servers without a GPU. On 4 CPU cores it made about 12 seconds of speech in about 8 seconds. The default engine, OmniVoice, needed about 5 seconds for each second of speech. PocketTTS speaks English, French, German, Portuguese, Italian and Spanish. Its model licence (CC-BY-4.0) allows commercial use. The OmniVoice model allows only non-commercial use.

1. In the Web UI, open the **Model Catalogue** and find **PocketTTS**.
2. Read its licence and conditions. If you agree, accept them.
3. Open **Settings → Engines** and select **PocketTTS** as the speech engine.

PocketTTS then speaks with a built-in voice for each language. You need no account for this.

To clone a voice with PocketTTS, two more steps are necessary:

1. Sign in at `huggingface.co/kyutai/pocket-tts` and accept the access agreement there.
2. Create a Hugging Face token and save it in the Web UI settings.

PocketTTS cannot design a voice from a description. Use OmniVoice for that.

## Connecting AI agents

1. Run **Connect AI Agents** for public settings templates for Claude Code, Codex, Hermes Agent, OpenClaw and OpenAI-compatible apps. They contain only `YOUR_VOICESTUDIO_API_KEY` placeholders, never your key. Replace the placeholder privately in your client with the key you copied before saving **API Key**. Never paste a real key into chat, shell history or logs.
2. If the agent runs on another computer, that computer must trust your server's root certificate. Download the certificate from your StartOS system settings and add it to the computer's trust store. For Node-based agents, you can also set the `NODE_EXTRA_CA_CERTS` environment variable to the certificate file.
3. Each agent sends its own client id (for example `claude-code`). In the Web UI you can give each agent its own voice.

To have an agent put VoiceStudio audio into videos, install HyperFrames on the same server. Its agent tools then include speech, voice cloning, voice design, transcription and dubbing, and they write the audio straight into your HyperFrames project.

## Actions

- **API Key**: proposes a fresh key in a masked input with a generate button; you can also supply a key. Copy it before saving. Saving replaces the installed key and VoiceStudio restarts; the action never retrieves the old key or returns a key. Existing keys are preserved on upgrade and when opening/cancelling the form. If you still have the current key, keep using it. If you lost it, save a replacement and update every external agent/app. Same-server services such as HyperFrames pick it up when they restart. Use the trusted UI, not an agent/CLI that could log the input.
- **Connect AI Agents**: settings for AI agents and OpenAI-compatible apps.
- **Usage Analytics**: off by default, and VoiceStudio then sends no usage analytics and no automatic failure reports. When you turn it on, the Web UI asks for your consent to each.

## Outbound network policy

This package runs VoiceStudio in an isolated network with a proxy that admits only HTTPS requests naming Hugging Face (`huggingface.co` and `hf.co`) in both the tunnel and TLS handshake. Direct connections, community mirrors, cloud providers and other named sites are blocked. **It does not check the contents of encrypted traffic or who published a file on Hugging Face**, so it is not a content-provenance guarantee. If the isolation cannot start, VoiceStudio will not start either. The setup wizard may say the network is offline because its raw probe cannot use the proxy; model downloads through Hugging Face can still work.

This keeps VoiceStudio's own settings and probes inside the boundary. It does not contain VoiceStudio if VoiceStudio itself is broken into: the app runs as root in its own container and can rewrite the files that start it, so code running inside it could get out. Guard the API key and who can reach the interface, and treat that as the real boundary.

This also means optional engine installs from GitHub/PyPI (PocketTTS is already included), cloud translation, and dubbing from a web link will not work. The package has **not yet passed a real StartOS install and model test**. Do not install this candidate on a restricted server until that check is complete. No model licence is accepted for you; choose and review each model in the Web UI.

## Requirements

StartOS 0.4.3 or later, on an x86_64 server.

## Hardware

VoiceStudio runs on the CPU. With PocketTTS, narration is faster than real time on 4 CPU cores and uses about 3 GB of memory. Transcription is also practical on a CPU. With OmniVoice, long narration and dubbing are slow on a CPU: a GPU is often 10 to 50 times faster. If you add an NVIDIA GPU to your server, VoiceStudio uses it automatically.
