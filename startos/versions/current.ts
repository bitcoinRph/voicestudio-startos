import { IMPOSSIBLE, VersionInfo } from '@start9labs/start-sdk'

export const current = VersionInfo.of({
  version: '0.6.1:0',
  releaseNotes: {
    en_US:
      'VoiceStudio 0.6.1. The health check now shows the startup step and reports a failed startup. Engines you install and the Hugging Face mirror setting survive a restart. Services built with the current StartOS SDK can reach the MCP server.',
    es_ES:
      'VoiceStudio 0.6.1. La comprobación de estado muestra ahora el paso de inicio e informa de un inicio fallido. Los motores que instales y el ajuste del espejo de Hugging Face se conservan tras un reinicio. Los servicios creados con el SDK actual de StartOS pueden acceder al servidor MCP.',
    de_DE:
      'VoiceStudio 0.6.1. Die Zustandsprüfung zeigt jetzt den Startschritt und meldet einen fehlgeschlagenen Start. Installierte Engines und die Einstellung für den Hugging-Face-Spiegel bleiben nach einem Neustart erhalten. Dienste, die mit dem aktuellen StartOS-SDK gebaut wurden, erreichen den MCP-Server.',
    pl_PL:
      'VoiceStudio 0.6.1. Kontrola stanu pokazuje teraz etap uruchamiania i zgłasza nieudane uruchomienie. Zainstalowane silniki i ustawienie serwera lustrzanego Hugging Face pozostają po restarcie. Usługi zbudowane za pomocą aktualnego SDK StartOS mogą łączyć się z serwerem MCP.',
    fr_FR:
      "VoiceStudio 0.6.1. Le contrôle d'état affiche désormais l'étape de démarrage et signale un démarrage échoué. Les moteurs installés et le réglage du miroir Hugging Face sont conservés après un redémarrage. Les services créés avec le SDK StartOS actuel peuvent joindre le serveur MCP.",
  },
  migrations: {
    up: async ({ effects }) => {},
    down: IMPOSSIBLE,
  },
})
