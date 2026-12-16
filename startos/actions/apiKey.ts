import { credentialsJson } from '../fileModels/credentials.json'
import { i18n } from '../i18n'
import { sdk } from '../sdk'

const { InputSpec, Value } = sdk
const generatedKey = { charset: 'a-z,A-Z,0-9', len: 40 }

const inputSpec = InputSpec.of({
  apiKey: Value.text({
    name: i18n('API Key'),
    description: i18n(
      'Copy this proposed key before saving, or enter your own. Saving replaces the installed key. The installed key is never shown or prefilled.',
    ),
    default: generatedKey,
    generate: generatedKey,
    required: true,
    masked: true,
    minLength: 32,
    maxLength: 128,
    patterns: [
      {
        regex: '^[A-Za-z0-9_-]{32,128}$',
        description: i18n(
          'Use 32 to 128 letters, digits, underscores or hyphens.',
        ),
      },
    ],
  }),
})

export const apiKey = sdk.Action.withInput(
  'api-key',

  async ({ effects }) => ({
    name: i18n('API Key'),
    description: i18n(
      'Set a key for the web UI, REST API and MCP server. Copy it from the masked input before saving; the result contains no key.',
    ),
    warning: i18n(
      'Replace the key. VoiceStudio restarts. Update every agent and app outside StartOS; services on this server pick up the new key when they restart.',
    ),
    allowedStatuses: 'any',
    group: null,
    visibility: 'enabled',
  }),

  inputSpec,

  async ({ effects }) => null,

  async ({ effects, input }) => {
    // The action runner can be called without submitting the UI form. Recheck
    // the value here before writing the persistent credential file.
    if (
      typeof input.apiKey !== 'string' ||
      !/^[A-Za-z0-9_-]{32,128}$/.test(input.apiKey)
    ) {
      throw new Error('API key must use 32 to 128 safe ASCII characters')
    }
    await credentialsJson.merge(effects, { apiKey: input.apiKey })

    return {
      version: '1',
      title: i18n('API Key'),
      message: i18n(
        'API key saved. Use the key you copied before saving. This result contains no credential. Update external clients and restart dependent services.',
      ),
      result: null,
    }
  },
)
