/**
 * Text the shared helpers in `src/lib` write: format names, relative times, the book statuses,
 * the quality checks and stage lines, time left, placeholder problems and the frontend's own
 * error messages (the server's messages are shown as it wrote them).
 */
import { defineMessages } from '../define'

/** "1 block", "3 blocks": singular only for exactly one. */
const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

export default defineMessages({
  en: {
    formats: {
      book: { epub: 'EPUB', pdf: 'PDF', docx: 'Word', md: 'Markdown', txt: 'Plain text' },
      output: {
        epub: 'EPUB',
        'bilingual-epub': 'Bilingual EPUB',
        docx: 'Word document',
        md: 'Markdown',
        txt: 'Plain text',
        pdf: 'PDF',
      },
      pdfPageSize: { a5: 'A5', a4: 'A4', 'us-letter': 'US Letter', '6x9in': '6 × 9 in' },
    },
    includedInPlan: 'Included in your plan',
    detectedLanguage: 'Detected language',
    relative: {
      justNow: 'Just now',
      minutesAgo: (n: number) => `${n} min ago`,
      hoursAgo: (n: number) => `${n} h ago`,
      yesterday: 'Yesterday',
      daysAgo: (n: number) => `${n} days ago`,
    },
    status: {
      new: 'Not started',
      translating: 'Translating',
      paused: 'Paused',
      done: 'Translated',
      attention: 'Needs attention',
    },
    checks: {
      placeholders: 'Formatting',
      length_ratio: 'Length',
      untranslated: 'Untranslated',
      glossary: 'Glossary',
      artifacts: 'Stray markup',
      dialogue: 'Dialogue',
      meaning: 'Meaning',
      alignment: 'Misaligned',
    },
    stage: {
      analyzing: 'Analyzing the book for names, terms and style…',
      analysisFailed: (error: string) => `The analysis failed (${error}); the translation went on without it.`,
      unknownError: 'unknown error',
      analysisDone: (added: number) => `Analysis: ${count(added, 'new glossary entry', 'new glossary entries')}.`,
      reviewing: (corrected: number) =>
        corrected ? `Reviewing the translation (${count(corrected, 'block', 'blocks')} corrected so far)…` : 'Reviewing the translation…',
      checking: 'Checking the translation…',
      reviewFailed: 'The review stopped early.',
      checksDone: (findings: number, flagged: number) => `Checks: ${count(findings, 'finding', 'findings')} in ${count(flagged, 'block', 'blocks')}.`,
      checksRevised: (findings: number, flagged: number, revised: number, confirmed: number) =>
        `Checks: ${count(findings, 'finding', 'findings')} in ${count(flagged, 'block', 'blocks')}; the engine corrected ${count(revised, 'block', 'blocks')}` +
        (confirmed ? ` and found false alarms in ${count(confirmed, 'block', 'blocks')}.` : '.'),
    },
    remaining: {
      estimating: 'Estimating time left…',
      finishing: 'Finishing',
      underAMinute: 'Less than a minute left',
      /** `duration` is "12 min", "2 h 15 min", "1 d 2 h". */
      about: (duration: string) => `About ${duration} left`,
    },
    reading: {
      lastPageOfChapter: 'Last page of the chapter',
      almostDone: 'Almost done',
      leftInChapter: (duration: string) => `${duration} left in chapter`,
      leftInBook: (duration: string) => `${duration} left in book`,
    },
    number: {
      enter: 'Enter a number.',
      whole: 'Enter a whole number.',
      range: (min: string, max: string) => `Enter a number from ${min} to ${max}.`,
    },
    csv: {
      unterminated: 'The file ends inside a quoted cell.',
      emptyTerm: (row: number) => `Row ${row}: the term is empty.`,
      tooManyColumns: (row: number) => `Row ${row}: expected at most 3 columns.`,
    },
    placeholders: {
      comment: 'comment',
      processingInstruction: 'processing instruction',
      unknownTitle: (shown: string) => `Unknown placeholder ${shown}`,
      unknownDescription: (shown: string) => `unknown ${shown}`,
      start: (name: string) => `start of ${name}`,
      end: (name: string) => `end of ${name}`,
      keptAsIs: (name: string, inner: string) => `${name} (kept as is): ${inner}`,
      missing: (name: string) => `The ${name} marker is missing. Undo, or cancel the edit to get it back.`,
      duplicated: (name: string) => `The ${name} marker appears more than once.`,
      unknown: (n: number | null | undefined) => `The text contains a marker (#${n}) that the original does not have.`,
      badNesting: (name: string) => `The ${name} markers overlap another formatting span; keep each pair inside the other.`,
    },
    chunkFailed: 'The engine could not translate this chunk.',
    network: 'Cannot reach the local server. Check that `obt serve` is still running.',
    httpError: (status: number) => `The server answered with an unexpected error (HTTP ${status}).`,
  },
  pt: {
    formats: {
      book: { epub: 'EPUB', pdf: 'PDF', docx: 'Word', md: 'Markdown', txt: 'Texto simples' },
      output: {
        epub: 'EPUB',
        'bilingual-epub': 'EPUB bilíngue',
        docx: 'Documento do Word',
        md: 'Markdown',
        txt: 'Texto simples',
        pdf: 'PDF',
      },
      pdfPageSize: { a5: 'A5', a4: 'A4', 'us-letter': 'Carta (EUA)', '6x9in': '6 × 9 pol' },
    },
    includedInPlan: 'Incluído no seu plano',
    detectedLanguage: 'Idioma detectado',
    relative: {
      justNow: 'Agora mesmo',
      minutesAgo: (n) => `há ${n} min`,
      hoursAgo: (n) => `há ${n} h`,
      yesterday: 'Ontem',
      daysAgo: (n) => `há ${n} dias`,
    },
    status: {
      new: 'Não iniciado',
      translating: 'Traduzindo',
      paused: 'Pausado',
      done: 'Traduzido',
      attention: 'Precisa de atenção',
    },
    checks: {
      placeholders: 'Formatação',
      length_ratio: 'Tamanho',
      untranslated: 'Não traduzido',
      glossary: 'Glossário',
      artifacts: 'Marcação solta',
      dialogue: 'Diálogo',
      meaning: 'Sentido',
      alignment: 'Desalinhado',
    },
    stage: {
      analyzing: 'Analisando o livro em busca de nomes, termos e estilo…',
      analysisFailed: (error) => `A análise falhou (${error}); a tradução continuou sem ela.`,
      unknownError: 'erro desconhecido',
      analysisDone: (added) => `Análise: ${count(added, 'nova entrada', 'novas entradas')} no glossário.`,
      reviewing: (corrected) =>
        corrected ? `Revisando a tradução (${count(corrected, 'bloco corrigido', 'blocos corrigidos')} até agora)…` : 'Revisando a tradução…',
      checking: 'Verificando a tradução…',
      reviewFailed: 'A revisão parou antes do fim.',
      checksDone: (findings, flagged) => `Verificações: ${count(findings, 'problema', 'problemas')} em ${count(flagged, 'bloco', 'blocos')}.`,
      checksRevised: (findings, flagged, revised, confirmed) =>
        `Verificações: ${count(findings, 'problema', 'problemas')} em ${count(flagged, 'bloco', 'blocos')}; o mecanismo corrigiu ${count(revised, 'bloco', 'blocos')}` +
        (confirmed ? ` e achou alarmes falsos em ${count(confirmed, 'bloco', 'blocos')}.` : '.'),
    },
    remaining: {
      estimating: 'Calculando o tempo restante…',
      finishing: 'Finalizando',
      underAMinute: 'Falta menos de um minuto',
      about: (duration) => `Faltam cerca de ${duration}`,
    },
    reading: {
      lastPageOfChapter: 'Última página do capítulo',
      almostDone: 'Quase no fim',
      leftInChapter: (duration) => `Faltam ${duration} no capítulo`,
      leftInBook: (duration) => `Faltam ${duration} no livro`,
    },
    number: {
      enter: 'Digite um número.',
      whole: 'Digite um número inteiro.',
      range: (min, max) => `Digite um número de ${min} a ${max}.`,
    },
    csv: {
      unterminated: 'O arquivo termina dentro de uma célula entre aspas.',
      emptyTerm: (row) => `Linha ${row}: o termo está vazio.`,
      tooManyColumns: (row) => `Linha ${row}: são permitidas no máximo 3 colunas.`,
    },
    placeholders: {
      comment: 'comentário',
      processingInstruction: 'instrução de processamento',
      unknownTitle: (shown) => `Marcador desconhecido ${shown}`,
      unknownDescription: (shown) => `desconhecido ${shown}`,
      start: (name) => `início de ${name}`,
      end: (name) => `fim de ${name}`,
      keptAsIs: (name, inner) => `${name} (mantido como está): ${inner}`,
      missing: (name) => `O marcador ${name} está faltando. Desfaça ou cancele a edição para recuperá-lo.`,
      duplicated: (name) => `O marcador ${name} aparece mais de uma vez.`,
      unknown: (n) => `O texto contém um marcador (#${n}) que o original não tem.`,
      badNesting: (name) => `Os marcadores ${name} se sobrepõem a outro trecho formatado; mantenha cada par dentro do outro.`,
    },
    chunkFailed: 'O mecanismo não conseguiu traduzir este trecho.',
    network: 'Não foi possível acessar o servidor local. Verifique se `obt serve` ainda está em execução.',
    httpError: (status) => `O servidor respondeu com um erro inesperado (HTTP ${status}).`,
  },
  es: {
    formats: {
      book: { epub: 'EPUB', pdf: 'PDF', docx: 'Word', md: 'Markdown', txt: 'Texto plano' },
      output: {
        epub: 'EPUB',
        'bilingual-epub': 'EPUB bilingüe',
        docx: 'Documento de Word',
        md: 'Markdown',
        txt: 'Texto plano',
        pdf: 'PDF',
      },
      pdfPageSize: { a5: 'A5', a4: 'A4', 'us-letter': 'Carta (EE. UU.)', '6x9in': '6 × 9 pulg' },
    },
    includedInPlan: 'Incluido en tu plan',
    detectedLanguage: 'Idioma detectado',
    relative: {
      justNow: 'Justo ahora',
      minutesAgo: (n) => `hace ${n} min`,
      hoursAgo: (n) => `hace ${n} h`,
      yesterday: 'Ayer',
      daysAgo: (n) => `hace ${n} días`,
    },
    status: {
      new: 'Sin empezar',
      translating: 'Traduciendo',
      paused: 'En pausa',
      done: 'Traducido',
      attention: 'Requiere atención',
    },
    checks: {
      placeholders: 'Formato',
      length_ratio: 'Longitud',
      untranslated: 'Sin traducir',
      glossary: 'Glosario',
      artifacts: 'Marcado suelto',
      dialogue: 'Diálogo',
      meaning: 'Sentido',
      alignment: 'Desalineado',
    },
    stage: {
      analyzing: 'Analizando el libro en busca de nombres, términos y estilo…',
      analysisFailed: (error) => `El análisis falló (${error}); la traducción continuó sin él.`,
      unknownError: 'error desconocido',
      analysisDone: (added) => `Análisis: ${count(added, 'nueva entrada', 'nuevas entradas')} en el glosario.`,
      reviewing: (corrected) =>
        corrected ? `Revisando la traducción (${count(corrected, 'bloque corregido', 'bloques corregidos')} hasta ahora)…` : 'Revisando la traducción…',
      checking: 'Comprobando la traducción…',
      reviewFailed: 'La revisión se detuvo antes de terminar.',
      checksDone: (findings, flagged) => `Comprobaciones: ${count(findings, 'problema', 'problemas')} en ${count(flagged, 'bloque', 'bloques')}.`,
      checksRevised: (findings, flagged, revised, confirmed) =>
        `Comprobaciones: ${count(findings, 'problema', 'problemas')} en ${count(flagged, 'bloque', 'bloques')}; el motor corrigió ${count(revised, 'bloque', 'bloques')}` +
        (confirmed ? ` y encontró falsas alarmas en ${count(confirmed, 'bloque', 'bloques')}.` : '.'),
    },
    remaining: {
      estimating: 'Calculando el tiempo restante…',
      finishing: 'Finalizando',
      underAMinute: 'Falta menos de un minuto',
      about: (duration) => `Quedan unos ${duration}`,
    },
    reading: {
      lastPageOfChapter: 'Última página del capítulo',
      almostDone: 'Casi terminado',
      leftInChapter: (duration) => `Quedan ${duration} del capítulo`,
      leftInBook: (duration) => `Quedan ${duration} del libro`,
    },
    number: {
      enter: 'Escribe un número.',
      whole: 'Escribe un número entero.',
      range: (min, max) => `Escribe un número de ${min} a ${max}.`,
    },
    csv: {
      unterminated: 'El archivo termina dentro de una celda entre comillas.',
      emptyTerm: (row) => `Fila ${row}: el término está vacío.`,
      tooManyColumns: (row) => `Fila ${row}: se admiten como máximo 3 columnas.`,
    },
    placeholders: {
      comment: 'comentario',
      processingInstruction: 'instrucción de procesamiento',
      unknownTitle: (shown) => `Marcador desconocido ${shown}`,
      unknownDescription: (shown) => `desconocido ${shown}`,
      start: (name) => `inicio de ${name}`,
      end: (name) => `fin de ${name}`,
      keptAsIs: (name, inner) => `${name} (se mantiene tal cual): ${inner}`,
      missing: (name) => `Falta el marcador ${name}. Deshaz o cancela la edición para recuperarlo.`,
      duplicated: (name) => `El marcador ${name} aparece más de una vez.`,
      unknown: (n) => `El texto contiene un marcador (#${n}) que el original no tiene.`,
      badNesting: (name) => `Los marcadores ${name} se solapan con otro fragmento con formato; mantén cada par dentro del otro.`,
    },
    chunkFailed: 'El motor no pudo traducir este fragmento.',
    network: 'No se puede acceder al servidor local. Comprueba que `obt serve` sigue en ejecución.',
    httpError: (status) => `El servidor respondió con un error inesperado (HTTP ${status}).`,
  },
})
