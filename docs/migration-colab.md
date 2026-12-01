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
