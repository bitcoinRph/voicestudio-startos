import { IMPOSSIBLE, VersionInfo } from '@start9labs/start-sdk'

export const current = VersionInfo.of({
  version: '0.6.1:2',
  releaseNotes: {
    en_US:
      'Run VoiceStudio behind a fail-closed network jail and a Hugging Face-only proxy. Other sites and direct connections are blocked, including community mirrors and cloud providers. Some optional engine installs and URL dubbing will not work. API keys stay out of action results and agent templates.',
    es_ES:
      'VoiceStudio usa una red aislada y un proxy que solo permite Hugging Face. Se bloquean las conexiones directas y otros sitios, incluidos espejos y proveedores en la nube. Algunas instalaciones de motores y el doblaje desde URL no funcionarán. Las claves no aparecen en los resultados ni las plantillas.',
    de_DE:
      'VoiceStudio läuft in einem isolierten Netzwerk mit einem Proxy nur für Hugging Face. Direkte Verbindungen und andere Websites, auch Spiegel und Cloud-Dienste, sind gesperrt. Manche Engine-Installationen und URL-Synchronisationen funktionieren nicht. Schlüssel erscheinen nicht in Ergebnissen oder Vorlagen.',
    pl_PL:
      'VoiceStudio działa w odizolowanej sieci z proxy tylko dla Hugging Face. Połączenia bezpośrednie i inne witryny, w tym serwery lustrzane i usługi w chmurze, są blokowane. Niektóre instalacje silników i dubbing z URL nie zadziałają. Klucze nie trafiają do wyników ani szablonów.',
    fr_FR:
      'VoiceStudio utilise un réseau isolé et un proxy limité à Hugging Face. Les connexions directes et les autres sites, dont les miroirs et services cloud, sont bloqués. Certains moteurs et le doublage depuis une URL ne fonctionneront pas. Les clés restent hors des résultats et modèles.',
  },
  migrations: {
    up: async ({ effects }) => {},
    down: IMPOSSIBLE,
  },
})
