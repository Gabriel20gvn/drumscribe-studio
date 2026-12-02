# Avaliação de louvor em português (experimental)

O teste público usa três áudios cantados disponibilizados pela Comissão Brasileira de Salmodia (https://salterio.com.br/), que declara CC0 para seu próprio material. São salmos/hinos, não um conjunto validado de worship contemporâneo com bateria. Não há anotações temporais verificadas; os resultados públicos mostram execução, distribuição das previsões e tempo, **não acurácia**.

## Avaliação privada com referência humana

Use uma cópia local do branch experimental em ambiente com as dependências do pipeline e o worker All-in-One isolado conforme o workflow de pesquisa. Configure DRUMSCRIBE_STRUCTURE_PYTHON com o caminho absoluto do Python desse worker. Não execute áudio particular no GitHub Actions público. Guarde o manifesto e áudios fora do repositório.

Escolha três gravações completas, com autorização para processamento: louvor congregacional com refrões, gravação com ponte e dinâmica crescente, e adoração com repetições/trechos espontâneos. Anote cada seção ouvindo **a mesma gravação**, antes de ver a previsão. As marcações devem começar em zero, cobrir toda a duração, sem sobreposição ou lacunas. Tipos aceitos: intro, verse, chorus, bridge, instrumental, solo, break, outro, pre-chorus, post-chorus, unknown. Se uma região for ambígua, use unknown; não invente uma classificação.

Exemplo puramente ilustrativo (12 segundos, não corresponde a nenhuma música):
```json
[
  {
    "id": "exemplo",
    "audio": "exemplo.wav",
    "authorized_for_research": true,
    "reference": [
      {"start": 0, "end": 4, "label": "intro"},
      {"start": 4, "end": 12, "label": "verse"}
    ]
  }
]
```

O campo reference pode ser omitido para obter somente uma previsão local sem pontuação.
```sh
PYTHONPATH=. python experiments/structure/worship_pilot.py --manifest /caminho/privado/manifest.json --out /caminho/privado/resultados
```

O script não escreve na biblioteca e não envia áudio nem anotações a serviços. Os modelos podem baixar os pesos necessários na primeira execução. O resultado privado inclui as previsões temporais para revisão. Compare a acurácia por duração, F1 de refrões e F1 de fronteiras com tolerância de 0,5 e 3 segundos. A licença dos pesos All-in-One ainda limita este trabalho a pesquisa. Não use em produção antes de resolver os direitos e avaliar o conjunto de louvor.
