import { IMPOSSIBLE, VersionInfo } from '@start9labs/start-sdk'

export const current = VersionInfo.of({
  version: '0.6.1:3',
  releaseNotes: {
    en_US:
      'Adds PocketTTS, a speech engine made for CPUs, to the image. It needs well under one second of CPU time per second of speech, speaks six languages (English, French, German, Portuguese, Italian, Spanish) and its weights allow commercial use (CC-BY-4.0). Accept its licence in the Web UI (Model Catalogue), then select it under Settings. Its built-in voices need no account. Voice cloning with it needs a Hugging Face token and the access agreement for its model. Includes the network jail of 0.6.1:2.',
    es_ES:
      'Añade PocketTTS, un motor de voz hecho para CPU. Necesita bastante menos de un segundo de CPU por segundo de voz, habla seis idiomas (inglés, francés, alemán, portugués, italiano, español) y sus pesos permiten el uso comercial (CC-BY-4.0). Acepte su licencia en la interfaz web (Catálogo de modelos) y selecciónelo en Ajustes. Sus voces integradas no requieren cuenta. La clonación de voz requiere un token de Hugging Face y aceptar el acuerdo de acceso de su modelo. Incluye el aislamiento de red de 0.6.1:2.',
    de_DE:
      'Fügt PocketTTS hinzu, eine Sprach-Engine für CPUs. Sie braucht deutlich weniger als eine Sekunde CPU-Zeit pro Sekunde Sprache, spricht sechs Sprachen (Englisch, Französisch, Deutsch, Portugiesisch, Italienisch, Spanisch) und ihre Gewichte erlauben kommerzielle Nutzung (CC-BY-4.0). Akzeptieren Sie die Lizenz in der Weboberfläche (Modellkatalog) und wählen Sie die Engine in den Einstellungen. Die eingebauten Stimmen brauchen kein Konto. Das Klonen von Stimmen braucht ein Hugging-Face-Token und die Zugangsvereinbarung des Modells. Enthält die Netzwerkisolierung aus 0.6.1:2.',
    pl_PL:
      'Dodaje PocketTTS, silnik mowy dla procesorów CPU. Potrzebuje znacznie mniej niż sekundy pracy CPU na sekundę mowy, obsługuje sześć języków (angielski, francuski, niemiecki, portugalski, włoski, hiszpański), a jego wagi pozwalają na użytek komercyjny (CC-BY-4.0). Zaakceptuj licencję w interfejsie WWW (Katalog modeli) i wybierz silnik w Ustawieniach. Wbudowane głosy nie wymagają konta. Klonowanie głosu wymaga tokenu Hugging Face i akceptacji umowy dostępu do modelu. Zawiera izolację sieci z wersji 0.6.1:2.',
    fr_FR:
      "Ajoute PocketTTS, un moteur vocal conçu pour les processeurs. Il demande bien moins d'une seconde de calcul par seconde de parole, parle six langues (anglais, français, allemand, portugais, italien, espagnol) et ses poids autorisent l'usage commercial (CC-BY-4.0). Acceptez sa licence dans l'interface web (Catalogue de modèles), puis sélectionnez-le dans les Réglages. Ses voix intégrées ne demandent aucun compte. Le clonage de voix demande un jeton Hugging Face et l'accord d'accès de son modèle. Inclut l'isolation réseau de la version 0.6.1:2.",
  },
  migrations: {
    up: async ({ effects }) => {},
    down: IMPOSSIBLE,
  },
})
