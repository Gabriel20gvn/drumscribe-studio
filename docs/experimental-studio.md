# DrumScribeStudio — laboratório de seções

Somente pesquisa não comercial, Linux/WSL, CPU e acesso local. Não é implantação da versão oficial, nem serviço de hospedagem. A licença dos pesos de estrutura ainda precisa ser resolvida antes de qualquer distribuição comercial. O teste do navegador usa apenas áudio sintético original.

Prepare os ambientes Python 3.10 conforme .github/workflows/structure-studio.yml (pipeline e worker All-in-One isolado). Em um terminal local configure:

```sh
export DRUMSCRIBE_RESEARCH_ONLY=1
export DRUMSCRIBE_USER=studio
export DRUMSCRIBE_PASSWORD="$(python -c 'import secrets; print(secrets.token_hex(24))')"
export DRUMSCRIBE_ORIGIN=http://127.0.0.1:8765
export DRUMSCRIBE_EXPERIMENT_ROOT="$HOME/drumscribe-laboratorio"
export DRUMSCRIBE_STRUCTURE_PYTHON="/caminho/absoluto/structure-venv/bin/python"
python -m uvicorn experiments.structure.serve_studio:app --host 127.0.0.1 --port 8765
```

Abra http://127.0.0.1:8765/experiments/structure/ com as credenciais que configurou. Nunca use a biblioteca original como pasta do laboratório; a pasta inicial deve estar vazia e fora do repositório. Faça backup da biblioteca e do SQLite em metadata após encerrar o servidor. O limite inicial é 20 itens, 2 GiB de biblioteca (reserva de 384 MiB por novo item), WAV PCM16 de 8–300 s, 64 MiB e um processamento por vez. Sem links YouTube, nuvem, exclusão remota ou acesso externo. As seções são sugestões; falha da análise permite edição manual. Notas e tempos originais não são alterados ao editar cores. A interface e áudio são autenticados; não exponha a porta por túnel nem rode múltiplos workers. O estado do processamento não sobrevive a reinício, mas itens finalizados permanecem no disco. A validação musical e os limites de segurança operacional permanecem experimentais. A versão de cinco minutos exige pelo menos 2 GiB livres antes de iniciar, limita o worker a 1200 s e registra tempos, tamanho de saída e picos de RSS separados do processo principal e do maior filho. Esses picos não equivalem à memória total simultânea. O limite de disco é uma verificação preventiva e de saída, não uma quota rígida do sistema. O benchmark usa o mesmo áudio sintético de 300 s do teste anterior; não comprova precisão musical real.
