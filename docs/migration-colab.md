# Migração do backend do Google Colab

## Ordem de trabalho
1. Validar compatibilidade CPU (concluído).
2. Medir desempenho em áudio de cinco minutos (concluído).
3. Empacotar backend portátil e testar em contêiner isolado.
4. Selecionar hospedagem legítima sem mensalidade nem cartão, com memória e tempo de execução suficientes. Não usar GitHub Actions como servidor de produção.
5. Proteger API antes de exposição externa: autenticação, limites de upload e concorrência, CORS, armazenamento e política de retenção; não inserir tokens privados no frontend.
6. Validar geração completa, download de mídia autorizada, biblioteca e uso no celular. Preservar o Colab como alternativa até aprovação.
7. Corrigir problemas musicais registrados no [issue #1](https://github.com/Gabriel20gvn/drumscribe-studio/issues/1), sem alterar modelos durante a migração.

## Baseline CPU
[Execução de 5 min](https://github.com/Gabriel20gvn/drumscribe-studio/actions/runs/46752909420): 216,234 s, BPM 120, 150 compassos, 1847 notas. Pico RSS do Python 2200,3 MiB; maior subprocesso 2640,9 MiB. Picos individuais, não somar como medição simultânea. Planejar inicialmente 6–8 GB de RAM e medir consumo total em contêiner antes de dimensionar. Whisper small, Demucs htdemucs, ADTOF fixado no requirements. Teste sintético sem canto; não comprova precisão em música real ou download do YouTube. Comparativo T4 pendente.

## Candidato portátil
Dockerfile.cpu fixa PyTorch CPU e torchaudio compatíveis com baseline. Exclui músicas existentes e dados de trabalho do contexto de build. Não altera Dockerfile original, interface ou modelos. Instância local: build com docker build -f Dockerfile.cpu -t drumscribe-cpu . ; execução somente em loopback: docker run --rm -p 127.0.0.1:7860:7860 drumscribe-cpu. Não publicar a API atual diretamente na internet sem proteção. A biblioteca original do GitHub permanece intacta. Para testes locais de persistência, configurar volume separado antes de uso real.

## 01/12/2026 — testes da API e segurança
- [Docker inicial aprovado](https://github.com/Gabriel20gvn/drumscribe-studio/actions/runs/46755691760).
- [API ponta a ponta aprovada](https://github.com/Gabriel20gvn/drumscribe-studio/actions/runs/46756409450): 24 s de áudio sintético em 52,28 s (inclui recuperação e verificação), 12 compassos, 120,06 BPM, 8 arquivos recuperados e conferidos com SHA-256, biblioteca isolada. Limite de 6 GiB e 2 vCPU, sem OOM. Não é teste de música real.
- Perfil experimental `secure_app:app`: exige credenciais fortes via variáveis de ambiente, HTTPS no proxy em produção, origem exata, modo privado, 32 MiB de corpo, uma geração por vez, limite de 20 itens. Só aceita upload de formatos de áudio previstos; URL, cookies, tokens, exclusão remota e download de arquivos internos desativados. Não configurar credenciais no GitHub público ou no HTML. O Dockerfile original e a branch main não foram alterados. A imagem CPU ainda usa o modo local padrão; para o perfil privado, selecionar explicitamente `uvicorn secure_app:app --host 0.0.0.0 --port 7860 --workers 1` e configurar as três variáveis. Teste em CI com senha aleatória descartável.
- Antes de expor publicamente: verificar limites de duração de áudio e recursos do FFmpeg, armazenamento/retensão, restrição de saída de rede e proteção contra tentativas repetidas, TLS, persistência, uso no navegador e expiração de credenciais; o perfil atual não é aprovação de produção. A desativação de links externos e sincronização é temporária, não uma substituição definitiva do Colab.

## Hospedagem — pesquisa 01/12/2026
- Hugging Face Docker/CPU Basic requer assinatura para criar novo Space; não atende. [Docs](https://huggingface.co/docs/hub/spaces-overview)
- ZeroGPU: conta gratuita elegível (email verificado e mais de 30 dias) pode hospedar até dois Spaces Gradio. [Docs](https://huggingface.co/docs/hub/spaces-zerogpu). Candidato, requer adaptação do pipeline e teste de cotas, fila, autenticação e armazenamento. Não há Space criado nem conta autorizada nesta etapa.
- Modal: Starter inclui créditos mensais, mas condições de meio de pagamento e excedentes precisam confirmação; não cadastrar cartão ou contratar. [Pricing](https://modal.com/pricing)
- Koyeb free: 512 MiB, inadequado. [Docs](https://www.koyeb.com/docs)
- GitHub Actions permanece apenas CI, não produção.
- Nenhum provedor remoto foi contratado ou implantado. O aplicativo Colab permanece intacto; não realizar troca de backend antes de validar hospedagem e segurança.

## ZeroGPU — avaliação de viabilidade
Documentação oficial consultada em 01/12/2026: https://huggingface.co/docs/hub/spaces-zerogpu . Contas pessoais elegíveis, email verificado e idade superior a 30 dias podem hospedar 2 Spaces Gradio ZeroGPU. Cota de GPU por usuário gratuito de 5 minutos/dia (2 para anônimos), compartilhada entre Spaces. GPU padrão large: 48 GB. Não há GPU permanente. PyTorch suportado a partir de 2.8, Python 3.10.13 ou 3.12.12, Gradio 4+. Não é uma hospedagem Docker/FastAPI direta. Funções GPU devem usar o decorador spaces.GPU; o modelo Demucs atualmente roda em subprocesso, cuja compatibilidade com alocação GPU precisa ser demonstrada. Priorizar teste de compatibilidade das dependências com PyTorch 2.8 antes de adaptar o pipeline. O teste CPU não comprova compatibilidade com Blackwell, CUDA, Gradio ou cotas ZeroGPU. Não criar um Space sem confirmar elegibilidade da conta. Não publicar áudio privado, credenciais ou arquivos da biblioteca. Não usar GPU alocada para processamento CPU desnecessário. Medir duração real e comparar qualidade com baseline antes de decidir se o limite diário é suficiente. Manter Colab como fallback. 

## 01/12/2026 — Gradio e upload experimental
- [Gradio sintético aprovado](https://github.com/Gabriel20gvn/drumscribe-studio/actions/runs/46781881282): 24 segundos em 36,567 s, 120,06 BPM, 12 compassos; MusicXML, MIDI, ZIP, bateria e playback verificados. CPU; modelos previamente carregados; sem biblioteca persistente. O pacote oficial de teste continua sintético, sem uploads.
- Novo `experiments/zerogpu/private_upload.py`: protótipo separado que falha fora do modo de teste CPU local e sem credenciais; somente loopback, autenticação do Gradio, WAV PCM16 mono/estéreo, 8–48 kHz, máximo de 16 MiB e 60 s, um processamento por vez, fila de dois, cache temporário com limpeza configurada e retenção limitada de resultados na atividade de geração. Sem link externo, cookies, token ou publicação da biblioteca. Não incluído no pacote Space. Teste apenas com áudio artificial; não usar gravações pessoais antes de comprovar isolamento de cache/arquivos, expiração, controle de acesso remoto e segurança. Limites de upload e duração são escolhas experimentais, não requisitos definitivos.
- Contrato de integração: `/generate_upload` via cliente Gradio retorna relatório (BPM, compassos, offset, duração, status) e oito arquivos (MusicXML, MIDI, ZIP, drums/no_drums/vocals/bass/other). O site atual usa POST /api/process, polling /api/status e /api/files, além de /api/library; não é substituição direta. Antes de conectar: escolher gateway autenticado de mesma origem ou adaptador explícito para Gradio, testar autenticação e CORS no navegador, progresso/cancelamento, reprodução e downloads protegidos, sincronização e persistência da biblioteca. Não armazenar novos segredos no HTML/localStorage, não mudar o site oficial, não expor API pública de upload. Priorizar um adaptador após escolher hospedagem; o cliente Python em teste valida apenas o contrato local. Link YouTube continua pendente, assim como comparação GPU e correções do issue #1.


## 02/12/2026 — estado da migração e gates de aprovação

Evidências confirmadas:
- [Laboratório integrado de cinco minutos](https://github.com/Gabriel20gvn/drumscribe-studio/actions/runs/46931192978): 150 compassos, 120 BPM, persistência de correções após reiniciar servidor e abrir outro navegador. Biblioteca experimental separada da oficial.
- [Comparação A/B de RAM](https://github.com/Gabriel20gvn/drumscribe-studio/actions/runs/46933858835): mesma gravação sintética de 300 s e mesmo runner. RSS simultâneo amostrado da árvore do servidor: 5374,0 MiB (combined) versus 3456,5 MiB (split), redução de 35,68%. Tempo do worker: 426,281 s versus 421,099 s. Bumbo F1 0,973 em ambos; caixa 0,990 versus 0,992; chimbal 1,000 arredondado em ambos. Tons e pratos não detectados em ambos; manter issue #1 aberto. Uma execução por modo, caches não completamente controlados, RSS pode duplicar páginas compartilhadas e perder picos. Não é medição de RAM física nem precisão de músicas reais.
- [Nova interface experimental](https://github.com/Gabriel20gvn/drumscribe-studio/actions/runs/46935452636): teste de navegador aprovado, linha do tempo, salto de compassos, edição, áudio, zoom e persistência local. [Regressão integrada com a interface nova](https://github.com/Gabriel20gvn/drumscribe-studio/actions/runs/46935452631) ainda em execução no momento deste registro.

Decisão: usar split como candidato local de pesquisa; não alterar main, Colab, biblioteca oficial nem URLs de produção. A economia medida não aprova hospedagem com apenas 4 GiB. Planejar teste sob limite de 6 GiB (incluindo processo web, memória de upload, bibliotecas, pico de processamento, etc.) antes de reduzir o requisito. A arquitetura local FastAPI/SQLite não é automaticamente compatível com Gradio ZeroGPU. O pacote ZeroGPU sintético anterior continua separado e não incorpora o laboratório nem seus arquivos.

### Gates para uma migração reversível
- [x] Compatibilidade CPU e geração integrada de cinco minutos em runner de desenvolvimento.
- [x] Evidência experimental de redução de RSS, sem regressão dos indicadores sintéticos por instrumento.
- [x] Persistência em biblioteca experimental após reinício, sem mudança da partitura.
- [x] Teste visual isolado em navegador.
- [ ] Confirmar regressão integrada da interface nova.
- [ ] Empacotar candidato local com dependências fixadas, teste de memória sob limite real e teste de falhas.
- [ ] Validar elegibilidade de hospedagem sem cartão/mensalidade; não presumir que ZeroGPU está disponível. A revisão de elegibilidade já está planejada para 22/12/2026.
- [ ] Se ZeroGPU disponível, testar somente pacote sintético primeiro: importações, CUDA real, tempo reservado/consumido, fila e quota. Depois decidir arquitetura compatível, sem presumir que subprocessos CUDA ou armazenamento permanente funcionam.
- [ ] Resolver licença dos pesos All-in-One antes de distribuição/uso fora do permitido. Manter classificação manual como opção sem o modelo.
- [ ] Validar autenticação e isolamento, TLS, limites de requisição/duração, memória e disco, retenção, prevenção de abuso, persistência, reprodução e downloads no navegador. Não expor o servidor de laboratório por túnel.
- [ ] Preservar/acessar biblioteca original com autorização explícita, backup verificável e teste de restauração em cópia. Nunca publicar arquivos privados no GitHub público.
- [ ] Recuperar ou validar funcionalidade de links autorizados e fluxo do site existente; a versão experimental é upload WAV local, não substituto completo.
- [ ] Obter aprovação explícita para trocar o backend oficial. Manter configuração Colab e possibilidade de reversão, sem alterar dados originais.
- [ ] Após migração aprovada, tratar problemas musicais registrados e validar com gravações reais anotadas.

GitHub Actions é exclusivamente ambiente de testes. Nenhuma hospedagem remota foi contratada nem implantada nesta etapa.

### Candidato restrito de 6 GiB (teste em preparação)
A [regressão integrada](https://github.com/Gabriel20gvn/drumscribe-studio/actions/runs/46935452631) passou: segunda comparação reduziu RSS amostrado em 33,09%, com aumento de tempo de 14,09%, mesmas métricas de bateria, 150 compassos, 120 BPM e restauração após reinício. A melhora é de memória, não uma promessa de velocidade.

Dockerfile.studio-research usa CPU torch 2.8, worker isolado, usuário sem privilégios, contexto de build permitido por lista e persistência separada em /data. Workflow studio-container-limits.yml testa com 6 GiB, zero swap, 2 vCPU, navegador autenticado e recriação do contêiner com volumes. Registra memory.peak e memory.events de cgroup v2, incluindo cache de arquivos; navegador fica fora do contêiner. Registra também versões efetivamente instaladas, pois nem todas as dependências transitivas estão travadas. Usa áudio sintético, não músicas da biblioteca. Inclui teste unitário de falha simulada do worker e nova tentativa. O acesso permanece restrito à máquina local, sem exposição externa, sem publicação de imagem, sem tokens, sem substituir Colab. Licença do All-in-One e hospedagem remota continuam pendentes; teste não equivale a aprovação comercial nem de produção.
