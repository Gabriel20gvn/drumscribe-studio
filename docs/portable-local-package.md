# Pacote portátil do laboratório (local)

Este pacote Compose serve exclusivamente para validar instalação local, sem Colab. Não é um deploy externo, não usa biblioteca oficial nem prova elegibilidade para uma hospedagem gratuita remota. A licença de pesquisa não comercial continua aplicável.

Em Linux/WSL com Docker Compose instalado, configure um usuário local e uma senha forte via ambiente, sem gravá-los no repositório. Execute:

```sh
docker compose -f compose.studio-research.yml up -d --build
```

Abra http://127.0.0.1:8765/experiments/structure/ com as credenciais locais. A porta fica restrita ao loopback. O contêiner usa 2 CPUs, 4 GiB, sem swap, e volumes separados para dados e cache. Não use túnel, não exponha a porta, não conecte a biblioteca oficial. Para encerrar mantendo os volumes:

```sh
docker compose -f compose.studio-research.yml down
```

Não utilize down -v em uso real: remove volumes. O CI usa um projeto descartável e comprova apenas inicialização, autenticação, limites e preservação de arquivos sentinela após recriação. A geração completa foi testada separadamente no contêiner de pesquisa. A disponibilidade de um provedor remoto gratuito e a segurança para acesso externo continuam pendentes.
