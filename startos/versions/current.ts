import { IMPOSSIBLE, VersionInfo } from '@start9labs/start-sdk'

export const current = VersionInfo.of({
  version: '0.6.1:2',
  releaseNotes: {
    en_US:
      'Run VoiceStudio in a fail-closed network jail with a proxy limited to Hugging Face CONNECT and matching TLS server names. Direct connections, community mirrors and other named sites are blocked. Encrypted content and model publishers are not inspected. Optional engine installs and URL dubbing may not work. API keys stay out of action results and agent templates.',
    es_ES:
      'VoiceStudio usa una red aislada y un proxy que comprueba el nombre del túnel y de TLS para Hugging Face. Se bloquean las conexiones directas y otros sitios nombrados. No inspecciona el contenido cifrado ni quién publicó el modelo. Algunas instalaciones de motores y el doblaje desde URL no funcionarán. Las claves no aparecen en resultados ni plantillas.',
    de_DE:
      'VoiceStudio läuft in einem isolierten Netzwerk. Der Proxy prüft Tunnel- und TLS-Servernamen für Hugging Face. Direkte Verbindungen und andere benannte Seiten sind gesperrt. Verschlüsselte Inhalte und Herausgeber der Modelle werden nicht geprüft. Manche Engine-Installationen und URL-Synchronisationen funktionieren nicht. Schlüssel erscheinen nicht in Ergebnissen oder Vorlagen.',
    pl_PL:
      'VoiceStudio działa w odizolowanej sieci. Proxy sprawdza nazwę tunelu i serwera TLS dla Hugging Face. Połączenia bezpośrednie i inne nazwane witryny są blokowane. Zaszyfrowana treść i wydawcy modeli nie są sprawdzani. Niektóre instalacje silników i dubbing z URL nie zadziałają. Klucze nie trafiają do wyników ani szablonów.',
    fr_FR:
      'VoiceStudio utilise un réseau isolé. Le proxy vérifie les noms du tunnel et du serveur TLS pour Hugging Face. Les connexions directes et les autres sites nommés sont bloqués. Le contenu chiffré et les éditeurs des modèles ne sont pas vérifiés. Certains moteurs et le doublage depuis une URL ne fonctionneront pas. Les clés restent hors des résultats et modèles.',
  },
  migrations: {
    up: async ({ effects }) => {},
    down: IMPOSSIBLE,
  },
})
