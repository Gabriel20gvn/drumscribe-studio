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
