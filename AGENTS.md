# AGENTS.md

Instruções para agentes (Claude Code e afins) que trabalham neste repositório.
O contrato técnico de módulos está em `CONTRACTS.md`; este arquivo cobre
decisões de produto e de processo.

## Idioma

- **Tudo em português (pt-BR).** A partir de 2026-12-12 o projeto deixa de
  traduzir a interface para en/es/fr/zh: texto novo de UI, mensagens de erro do
  backend, notificações, documentação e comentários vão direto em português.
- Não adicione chaves novas em `frontend/src/i18n/locales/{en,es,fr,zh}`.
  Chaves que já existem permanecem; não é preciso removê-las agora.
- O fallback do i18n (`lang → pt → chave`) já cobre idiomas sem tradução: uma
  chave só em `pt/dash.json` funciona mesmo quando o usuário escolhe outro
  idioma, e o seletor de idiomas continua existindo até decidirmos removê-lo.
- Conteúdo gerado pelo agente (respostas do chat, Telegram, proatividade)
  segue o idioma configurado em `settings.language`, que neste projeto é `pt`.
  A regra acima é sobre strings escritas no código, não sobre a saída do LLM.

## Commits

- Mensagens de commit em português, no imperativo e em minúsculas quando fizer
  sentido (`telegram: detecta o id de quem escreve para o bot`), seguindo o
  histórico já existente no repositório.
