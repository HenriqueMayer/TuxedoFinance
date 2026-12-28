[English](README.md) · [Português (Brasil)](README.pt-BR.md) · **[Prévia ao vivo ↗](https://henriquemayer.github.io/TuxedoFinance/pt-br/)**

# Tuxedo Finance

**Finanças pessoais que rodam no seu computador.** Você lança o que aconteceu,
em poucos segundos, e o Início responde: quanto resta neste mês, para onde foi
o dinheiro e o que vence. Feito para uma pessoa e pensado para o Brasil: fatura
com parcelas, salário, mais de uma moeda. Código disponível, gratuito para uso
não comercial.

<a href="https://henriquemayer.github.io/TuxedoFinance/pt-br/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/pt-br/home-dark.png">
    <img src="docs/images/pt-br/home.png" width="1280" alt="Início: R$ 896,30 para gastar, para onde foi o dinheiro por categoria e o que vence em breve">
  </picture>
</a>

**[Abrir a prévia ao vivo](https://henriquemayer.github.io/TuxedoFinance/pt-br/)**:
o próprio aplicativo, no seu navegador, com os registros de um dono fictício.
Nada para instalar, e nada é salvo.

## O que ele faz

| Lugar | Responde | O que você faz ali |
|---|---|---|
| **Início** | Como está este mês? | Lê quanto resta para gastar, para onde foi o dinheiro, o que vence, seu patrimônio e suas metas |
| **Transações** | O que eu registrei? | Lança em segundos, com parcelas ou repetição mensal. Importa um extrato do banco (OFX ou CSV) e revisa cada linha |
| **Carteira** | O que eu tenho e o que eu devo? | Mantém contas, cartões e faturas, transferências, investimentos, pontos e milhas, e outras moedas |
| **Planejar** | O que eu pretendo? | Define um limite, orçamentos e metas, olha os próximos meses e fecha cada mês |

**Analisar**, no Início, lê até 60 meses: receitas e despesas, para onde foi o
dinheiro, cartões de crédito, patrimônio e investimentos. Tudo em português do
Brasil e em inglês, claro e escuro, no computador e no celular.

| Planejar | Análise |
|---|---|
| <img src="docs/images/pt-br/plan.png" alt="Planejar: o limite do mês, orçamentos por categoria e metas" width="610"> | <img src="docs/images/pt-br/analysis.png" alt="A análise: receitas e despesas de cinco meses, com o controle de período" width="610"> |

## Como instalar

Você precisa do [Docker](https://docs.docker.com/get-started/get-docker/) com o
Compose. Em uma pasta nova:

```bash
curl -fLO https://github.com/HenriqueMayer/TuxedoFinance/releases/latest/download/compose.yaml
curl -fL -o .env https://github.com/HenriqueMayer/TuxedoFinance/releases/latest/download/docker.env.example
docker compose run --rm web python -c "import secrets; print(secrets.token_urlsafe(50))"
```

O último comando mostra uma chave. Coloque-a no `.env`, no lugar do
`SECRET_KEY` de exemplo. Então rode `docker compose up -d`, abra
http://127.0.0.1:8000 e crie o seu usuário.

[Getting started](docs/getting-started.md) continua dali: seus formatos, o
primeiro lançamento e a primeira cópia. Para rodar a partir do código, veja
[Development](docs/development/README.md#first-run).

## Seus dados

- **Ficam com você.** Um arquivo SQLite no seu computador: sem conta em serviço
  nenhum, sem rastreador e sem chamada a banco.
- **Só o seu computador acessa.** Leia
  [Security and privacy](docs/security/README.md) antes de abrir para uma rede.
- **A cópia de segurança é por sua conta.** Nada copia o arquivo sozinho:
  [cópia e atualização](docs/operations/backup-and-update.md).

## Documentação

A documentação está em inglês.

| Você quer | Leia |
|---|---|
| Usar | [Getting started](docs/getting-started.md), [O que ele faz](docs/product/README.md), [Cópia e atualização](docs/operations/backup-and-update.md) |
| Trazer os dados do banco | [Importação de extrato](docs/product/statement-import.md), [Open Finance: opções e custos](docs/integrations/open-finance/README.md) |
| Mudar o código | [Arquitetura](docs/architecture/README.md), [Desenvolvimento](docs/development/README.md), [Como contribuir](CONTRIBUTING.md) |
| Saber o que vem depois | [Roadmap](docs/planning/roadmap.md), [Decisões](docs/decisions/README.md), [Mudanças](CHANGELOG.md) |

Todas as páginas estão no [índice](docs/README.md).

## Estado

[![Checagens](https://img.shields.io/github/actions/workflow/status/HenriqueMayer/TuxedoFinance/ci.yml?branch=main&style=flat&labelColor=1A2E26&color=176B52&label=checks)](https://github.com/HenriqueMayer/TuxedoFinance/actions/workflows/ci.yml)

Versão 2.0, mantida por uma pessoa. Ela tem um banco de dados novo, sem
atualização a partir da 1.x; a última versão 1.x é a
[`v1.0.2`](https://github.com/HenriqueMayer/TuxedoFinance/tree/v1.0.2). Para
avisar sobre um problema de segurança, veja [Security](SECURITY.md).

## Licença

[PolyForm Noncommercial 1.0.0](LICENSE). Você pode usar, mudar e compartilhar
para qualquer fim não comercial. O uso comercial não é permitido; por isso o
código é público, mas o projeto não é open source.
