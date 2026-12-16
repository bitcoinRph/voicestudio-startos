import { IMPOSSIBLE, VersionInfo } from '@start9labs/start-sdk'

export const current = VersionInfo.of({
  version: '0.6.1:1',
  releaseNotes: {
    en_US:
      'Copy or supply an API key in the masked action input before saving. Action results and agent templates contain no credentials. Existing keys and the dependent-service file contract are preserved. Defaults to the official Hugging Face endpoint with automatic selection disabled. Not a domain ban: upstream can still probe a community mirror; see the installation warning.',
    es_ES:
      'Copia o introduce una clave de API en la entrada oculta antes de guardar. Los resultados y las plantillas no contienen credenciales. Se conservan las claves existentes y el contrato para servicios dependientes. Usa por defecto Hugging Face oficial sin selección automática. No bloquea dominios: upstream aún puede sondear un espejo comunitario; consulta la advertencia de instalación.',
    de_DE:
      'Kopieren oder setzen Sie vor dem Speichern einen API-Schlüssel im maskierten Eingabefeld. Ergebnisse und Vorlagen enthalten keine Zugangsdaten. Bestehende Schlüssel und die Dateischnittstelle für abhängige Dienste bleiben erhalten. Standard ist Hugging Face ohne automatische Auswahl. Keine Domainsperre: Upstream kann einen Community-Spiegel prüfen; siehe Installationswarnung.',
    pl_PL:
      'Skopiuj lub wpisz klucz API w maskowanym polu przed zapisaniem. Wyniki i szablony nie zawierają danych uwierzytelniających. Istniejące klucze i kontrakt pliku dla zależnych usług pozostają bez zmian. Domyślnie oficjalny Hugging Face bez automatycznego wyboru. To nie blokada domen: upstream nadal może sprawdzać serwer społecznościowy; zobacz ostrzeżenie instalacji.',
    fr_FR:
      'Copiez ou saisissez une clé API dans le champ masqué avant de sauvegarder. Les résultats et modèles ne contiennent aucun identifiant secret. Les clés existantes et le contrat de fichier des services dépendants sont préservés. Hugging Face officiel par défaut, sans sélection automatique. Ce n’est pas un blocage de domaines : upstream peut encore sonder un miroir communautaire ; voir l’avertissement d’installation.',
  },
  migrations: {
    up: async ({ effects }) => {},
    down: IMPOSSIBLE,
  },
})
