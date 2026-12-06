/** The first-run assistant (E15-6). */
import { defineMessages } from '../define'

export default defineMessages({
  en: {
    title: 'Set up OpenBookTranslation',
    description: 'Get an AI engine ready to translate your books. Every step can be skipped.',
    welcome: {
      title: 'Welcome to OpenBookTranslation',
      language: 'Choose the language of the app. You can change it later in Settings → Appearance.',
      intro: 'It translates whole books, chapter by chapter, keeping their formatting, and lets you review every paragraph before you export the result.',
      engines:
        'The translating is done by an AI service you already use: your Claude or ChatGPT plan, a Google account, an API key, or free models that run on this computer. This short setup gets one ready. It runs on your computer and sends nothing about you anywhere.',
    },
    /** The steps' names (`steps.ts`), for screen readers. */
    steps: { welcome: 'Welcome', choose: 'Your AI', install: 'Install', signin: 'Sign in', updates: 'Updates', done: 'Done' },
    stepsLabel: 'Setup steps',
    stepOf: (step: number, total: number) => `Step ${step} of ${total}`,
    /** The cards of step 2 (`CHOICES` in `steps.ts`), by engine. */
    choices: {
      'claude-subscription': { title: 'Claude Pro or Max', text: 'Your Claude plan, through Claude’s own command-line tool.' },
      'codex-cli': { title: 'ChatGPT', text: 'Your ChatGPT plan, through OpenAI’s Codex CLI.' },
      'gemini-cli': { title: 'A Google account', text: 'Gemini through Google’s Gemini CLI, with a Gemini API key or a Code Assist license.' },
      ollama: { title: 'Free and offline', text: 'Open models that run on this computer with Ollama. Needs a few GB of disk space.' },
      'anthropic-api': { title: 'An Anthropic API key', text: 'Pay as you go, with a key from the Anthropic Console.' },
    },
    status: { checking: 'Checking…', notChecked: 'Not checked', needsModel: 'Needs a model' },
    choose: {
      title: 'Which AI do you already use?',
      sub: 'Pick the one you already pay for, or the free option. Engines marked Ready work already.',
      legend: 'Your AI service',
    },
    install: {
      title: (name: string) => `Install ${name}`,
      sub: 'The app runs the vendor’s official installer, only after you confirm.',
    },
    signin: {
      ready: (name: string) => `${name} is ready.`,
      notReady: (name: string) => `${name} is not ready.`,
      apiKeyTitle: 'Add your API key',
      apiKeySub: 'The key is kept in your system’s keychain, never in the app’s files.',
      ollamaTitle: 'Download a model',
      ollamaSub: 'Models run on this computer; nothing is sent anywhere.',
      signInTo: (name: string) => `Sign in to ${name}`,
      vendorSub: 'You sign in with the vendor’s own tool, so the app never handles your account.',
    },
    updates: { sub: 'Nothing is checked until you choose; you can change it later in Settings → About.' },
    done: {
      title: 'You’re all set',
      sub: 'Add a book to start translating. You can change engines any time in Settings → Engines.',
      useFor: (name: string) => `Use ${name} for new books`,
      notReady: (name: string) => `${name} is not ready yet. You can finish setting it up in Settings → Engines before you translate.`,
      noEngine: (name: string) => `No engine was chosen. New books use ${name} until you pick one in Settings → Engines.`,
    },
    footer: { notNow: 'Not now', start: 'Get started', finish: 'Finish', addBook: 'Add a book', skip: 'Skip this step' },
  },
  pt: {
    title: 'Configurar o OpenBookTranslation',
    description: 'Deixe um mecanismo de IA pronto para traduzir seus livros. Todas as etapas podem ser puladas.',
    welcome: {
      title: 'Boas-vindas ao OpenBookTranslation',
      language: 'Escolha o idioma do aplicativo. Você pode mudá-lo depois em Configurações → Aparência.',
      intro: 'Ele traduz livros inteiros, capítulo por capítulo, mantendo a formatação, e permite revisar cada parágrafo antes de exportar o resultado.',
      engines:
        'A tradução é feita por um serviço de IA que você já usa: seu plano do Claude ou do ChatGPT, uma conta do Google, uma chave de API ou modelos gratuitos que rodam neste computador. Esta configuração rápida deixa um deles pronto. Ela roda no seu computador e não envia nenhuma informação sobre você.',
    },
    steps: { welcome: 'Boas-vindas', choose: 'Sua IA', install: 'Instalar', signin: 'Entrar', updates: 'Atualizações', done: 'Concluído' },
    stepsLabel: 'Etapas da configuração',
    stepOf: (step, total) => `Etapa ${step} de ${total}`,
    choices: {
      'claude-subscription': { title: 'Claude Pro ou Max', text: 'Seu plano do Claude, pela ferramenta de linha de comando do próprio Claude.' },
      'codex-cli': { title: 'ChatGPT', text: 'Seu plano do ChatGPT, pelo Codex CLI da OpenAI.' },
      'gemini-cli': { title: 'Uma conta do Google', text: 'O Gemini pelo Gemini CLI do Google, com uma chave de API do Gemini ou uma licença do Code Assist.' },
      ollama: { title: 'Gratuito e offline', text: 'Modelos abertos que rodam neste computador com o Ollama. Precisa de alguns GB de espaço em disco.' },
      'anthropic-api': { title: 'Uma chave de API da Anthropic', text: 'Pague conforme o uso, com uma chave do Anthropic Console.' },
    },
    status: { checking: 'Verificando…', notChecked: 'Não verificado', needsModel: 'Precisa de um modelo' },
    choose: {
      title: 'Qual IA você já usa?',
      sub: 'Escolha a que você já paga ou a opção gratuita. Os mecanismos marcados como Pronto já funcionam.',
      legend: 'Seu serviço de IA',
    },
    install: {
      title: (name) => `Instalar ${name}`,
      sub: 'O aplicativo executa o instalador oficial do fornecedor, só depois que você confirmar.',
    },
    signin: {
      ready: (name) => `${name} está pronto.`,
      notReady: (name) => `${name} não está pronto.`,
      apiKeyTitle: 'Adicione sua chave de API',
      apiKeySub: 'A chave fica no chaveiro do seu sistema, nunca nos arquivos do aplicativo.',
      ollamaTitle: 'Baixe um modelo',
      ollamaSub: 'Os modelos rodam neste computador; nada é enviado para lugar nenhum.',
      signInTo: (name) => `Entre no ${name}`,
      vendorSub: 'Você entra com a ferramenta do próprio fornecedor, então o aplicativo nunca lida com sua conta.',
    },
    updates: { sub: 'Nada é verificado até você escolher; você pode mudar isso depois em Configurações → Sobre.' },
    done: {
      title: 'Tudo pronto',
      sub: 'Adicione um livro para começar a traduzir. Você pode trocar de mecanismo quando quiser em Configurações → Mecanismos.',
      useFor: (name) => `Usar ${name} para novos livros`,
      notReady: (name) => `${name} ainda não está pronto. Você pode terminar de configurá-lo em Configurações → Mecanismos antes de traduzir.`,
      noEngine: (name) => `Nenhum mecanismo foi escolhido. Novos livros usam ${name} até você escolher um em Configurações → Mecanismos.`,
    },
    footer: { notNow: 'Agora não', start: 'Começar', finish: 'Concluir', addBook: 'Adicionar um livro', skip: 'Pular esta etapa' },
  },
  es: {
    title: 'Configurar OpenBookTranslation',
    description: 'Deja un motor de IA listo para traducir tus libros. Puedes omitir cualquier paso.',
    welcome: {
      title: 'Te damos la bienvenida a OpenBookTranslation',
      language: 'Elige el idioma de la aplicación. Puedes cambiarlo más tarde en Configuración → Apariencia.',
      intro: 'Traduce libros enteros, capítulo por capítulo, conservando su formato, y te permite revisar cada párrafo antes de exportar el resultado.',
      engines:
        'La traducción la hace un servicio de IA que ya usas: tu plan de Claude o ChatGPT, una cuenta de Google, una clave de API o modelos gratuitos que se ejecutan en este equipo. Esta breve configuración deja uno listo. Se ejecuta en tu equipo y no envía nada sobre ti a ningún sitio.',
    },
    steps: { welcome: 'Bienvenida', choose: 'Tu IA', install: 'Instalar', signin: 'Iniciar sesión', updates: 'Actualizaciones', done: 'Listo' },
    stepsLabel: 'Pasos de la configuración',
    stepOf: (step, total) => `Paso ${step} de ${total}`,
    choices: {
      'claude-subscription': { title: 'Claude Pro o Max', text: 'Tu plan de Claude, a través de la herramienta de línea de comandos de Claude.' },
      'codex-cli': { title: 'ChatGPT', text: 'Tu plan de ChatGPT, a través de Codex CLI de OpenAI.' },
      'gemini-cli': {
        title: 'Una cuenta de Google',
        text: 'Gemini a través de Gemini CLI de Google, con una clave de API de Gemini o una licencia de Code Assist.',
      },
      ollama: { title: 'Gratis y sin conexión', text: 'Modelos abiertos que se ejecutan en este equipo con Ollama. Necesita algunos GB de espacio en disco.' },
      'anthropic-api': { title: 'Una clave de API de Anthropic', text: 'Pago por uso, con una clave de Anthropic Console.' },
    },
    status: { checking: 'Comprobando…', notChecked: 'Sin comprobar', needsModel: 'Necesita un modelo' },
    choose: {
      title: '¿Qué IA usas ya?',
      sub: 'Elige la que ya pagas o la opción gratuita. Los motores marcados como Listo ya funcionan.',
      legend: 'Tu servicio de IA',
    },
    install: {
      title: (name) => `Instalar ${name}`,
      sub: 'La aplicación ejecuta el instalador oficial del proveedor, solo después de que lo confirmes.',
    },
    signin: {
      ready: (name) => `${name} está listo.`,
      notReady: (name) => `${name} no está listo.`,
      apiKeyTitle: 'Añade tu clave de API',
      apiKeySub: 'La clave se guarda en el llavero de tu sistema, nunca en los archivos de la aplicación.',
      ollamaTitle: 'Descarga un modelo',
      ollamaSub: 'Los modelos se ejecutan en este equipo; no se envía nada a ningún sitio.',
      signInTo: (name) => `Inicia sesión en ${name}`,
      vendorSub: 'Inicias sesión con la herramienta del propio proveedor, así que la aplicación nunca maneja tu cuenta.',
    },
    updates: { sub: 'No se comprueba nada hasta que elijas; puedes cambiarlo más tarde en Configuración → Acerca de.' },
    done: {
      title: 'Todo listo',
      sub: 'Añade un libro para empezar a traducir. Puedes cambiar de motor cuando quieras en Configuración → Motores.',
      useFor: (name) => `Usar ${name} para libros nuevos`,
      notReady: (name) => `${name} aún no está listo. Puedes terminar de configurarlo en Configuración → Motores antes de traducir.`,
      noEngine: (name) => `No se eligió ningún motor. Los libros nuevos usan ${name} hasta que elijas uno en Configuración → Motores.`,
    },
    footer: { notNow: 'Ahora no', start: 'Empezar', finish: 'Terminar', addBook: 'Añadir un libro', skip: 'Omitir este paso' },
  },
})
