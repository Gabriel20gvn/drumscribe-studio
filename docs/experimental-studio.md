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

## API: BPM manual
O endpoint autenticado `POST /api/studio/generate?bpm_override=140` recebe o WAV PCM16 no corpo, com a origem e as credenciais já exigidas. O parâmetro é opcional (omiti-lo mantém o BPM automático), aceita valores finitos de 30 a 300, inclusive decimais, e é validado antes de receber o áudio. Ele controla a grade da partitura daquele processamento, sem acelerar ou desacelerar o áudio. A configuração, a resposta de início e o status retornam a escolha (`null` para automático). O resultado registra o BPM efetivo e o valor solicitado; a biblioteca experimental não publica resultados com BPM manual divergente. O controle visual ainda não foi integrado.

## Otimização experimental de memória
O modo padrão split encerra o processo Demucs/ADTOF/Whisper antes de iniciar o All-in-One, sem recalcular stems nem modificar a partitura. O modo combined é mantido exclusivamente para comparação de desenvolvimento. O CI executa ambos no mesmo runner e áudio sintético, compara BPM, compassos, F1 por instrumento, tempo e RSS simultâneo amostrado a cada 250 ms da árvore do servidor. RSS agregado pode contar páginas compartilhadas mais de uma vez e perder picos entre amostras; não é consumo físico exato. A comparação é de uma execução por modo, sem controlar completamente caches e variação aleatória. Não há promessa de melhoria antes da medição.

## Interface do laboratório
Painel responsivo, resumo de BPM e compassos, linha de seções consecutivas navegável, salto para compasso e atalhos de biblioteca/edição. O editor e a partitura continuam usando os mesmos metadados e formatos; a faixa de seções acompanha a paleta e o controle de visibilidade. As sugestões continuam revisáveis. Não é uma alteração da página oficial.
