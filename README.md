# SPX DockLog Analytics (Streamlit)

Dashboard operacional para análise de filas, ocupação de bancadas, ociosidade e intervenções manuais a partir de arquivos `.ZIP` com CSVs no padrão `DockLog_*.csv` e base opcional de espera de motoristas.

## Targets Configurados
- **Bancada vazia (ociosidade):** ≤ 3 min
- **Bancada ocupada:** ≤ 10 min
- **Espera do motorista para carregar:** ≤ 40 min

## Como rodar localmente
```bash
pip install -r requirements.txt
streamlit run app.py
