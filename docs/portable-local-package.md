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

## Ensaio de migração entre volumes (03/12/2026)

O CI cria duas bibliotecas sintéticas, grava uma revisão manual no SQLite, encerra o serviço, faz um snapshot local e restaura em outro projeto Compose com volume distinto. Compara SHA-256 da partitura e do registro retornado pela API, revisão, integridade SQLite e limites cgroup. Não exporta snapshots nem usa dados reais.

Procedimento para uma futura migração **experimental**, somente após confirmar que não há geração em andamento: pare o serviço, faça um backup frio do diretório /data/studio (biblioteca, marcador experimental e metadata SQLite) para armazenamento privado, com permissões restritas; mantenha o original intacto. Restaure apenas um backup próprio e confiável em volume vazio, sem sobrescrever a biblioteca original. Recrie o serviço, confirme hashes, revisões e integridade do banco. Não coloque backups com áudio em GitHub Actions, repositórios, logs ou serviços públicos. Cache dos modelos pode ser refeito, não é parte do backup. Não restaurar arquivos de terceiros. O ensaio não é uma migração da biblioteca oficial nem autorização para exposição externa.

## Escolha de hospedagem

- CPU Basic Hugging Face: 2 vCPU/16 GB, mas criação de novos Spaces de compute requer plano pago. Não usar como solução gratuita para uma nova conta. https://huggingface.co/docs/hub/pt/spaces-overview
- ZeroGPU: conta pessoal elegível com e-mail verificado e mais de 30 dias pode hospedar até dois Spaces gratuitos. Exige Gradio, adaptação de GPU, cotas, acesso e persistência a validar. https://huggingface.co/docs/hub/main/spaces-zerogpu
- Oracle Always Free: candidato ARM, exige confirmar recursos na região, compatibilidade de dependências e normalmente cartão para cadastro. Não criar conta ou VM sem autorização. https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier.htm
- Google Cloud e2-micro: 1 GB de memória, insuficiente. https://docs.cloud.google.com/compute/docs/general-purpose-machines

A execução local segue como alternativa sem assinatura (com custos próprios de energia e equipamento). Nenhum provedor remoto está aprovado; não há migração definitiva nem publicação neste commit. Antes de liberar acesso remoto, resolver licenças de modelos, autenticação/TLS e persistência.
