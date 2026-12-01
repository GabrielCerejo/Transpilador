# Transpilador `.gyu` (ScootTrack)

O PO escreve num arquivo `.gyu` (1) a **área permitida** para o tráfego de patinetes e (2) quantas **rodadas de captura sem movimentação** desativam um patinete. O transpilador lê esse arquivo e **gera um validador em Python** que confere o `output.csv` do `gerar.py`.

```
frota.gyu ──► [1 léxica] ──► [2 sintática] ──► [3 semântica] ──► [4 geração] ──► validador_*.py ──► relatório
              tokens          AST               modelo validado   código Python     (lê o output.csv)
```

## A linguagem

```
frota "ScootTrack Zona Oeste" {
    area {                        # polígono, na ordem das bordas: (latitude, longitude)
        (-23.54, -46.74)
        (-23.54, -46.66)
        (-23.64, -46.66)
        (-23.64, -46.74)
    }
    desativar_apos 5 rodadas_sem_movimento
    tolerancia 0 metros           # opcional (padrão 0)
}
```
Gramática: `frota := 'frota' STRING '{' { area | desativacao | tolerancia } '}'`. Comentários começam com `#`. Números usam **ponto** decimal.

## Uso
```
python gyu.py compilar frota.gyu -o validador.py      # gera o validador
python validador.py output.csv --json relatorio.json   # roda o validador gerado
python gyu.py validar frota.gyu output.csv             # compila e valida de uma vez
python gyu.py fases frota.gyu                          # mostra tokens, AST e modelo (para a aula de compiladores)
python -m unittest test_gyu -v                         # 32 testes
```
Códigos de saída: `0` aprovado · `1` há capturas fora da área · `2` erro (`.gyu` inválido, CSV ilegível).

## O que é validado
1. **Área:** cada captura precisa estar dentro do polígono (ponto exatamente na borda ou no vértice conta como dentro). Violações são listadas com patinete, rodada, linha do CSV, data/hora e coordenada. Também mostra a maior sequência de capturas seguidas fora da área (útil para a regra de "3 leituras consecutivas fora" do grafo).
2. **Desativação:** por patinete, em ordem de `dh`, uma rodada é **"sem movimentação"** quando a posição é igual à da captura anterior (ou a distância é ≤ `tolerancia`). Ao completar **N rodadas seguidas** sem movimentação, o patinete é marcado **DESATIVADO** (evento registrado uma vez). Se voltar a se mover, registra **REATIVADO**.
   - **Definição adotada:** N rodadas sem movimentação = N comparações consecutivas iguais, ou seja, **N+1 capturas na mesma posição**. Se o PO quiser contar capturas, basta subtrair 1 do N.

Desativações e reativações são **informativas** (não reprovam). O veredito só reprova por captura fora da área.

## Erros do `.gyu` (todos com linha e coluna)
Léxico (caractere inválido, texto sem fechar), sintático (falta vírgula, chave não fechada, item desconhecido) e semântico (menos de 3 vértices, latitude/longitude fora do intervalo, polígono auto-intersectante, área nula, rodadas não inteiras ou < 1, item ausente ou repetido). Os erros semânticos são listados todos de uma vez.

## Formato do CSV
O do `gerar.py`: `id_patinete, lat, lon, dh` (espaços depois das vírgulas são aceitos). Linhas inválidas são contadas no relatório, sem derrubar a validação.

## Limitações
O polígono é tratado como plano em graus (adequado para uma área urbana pequena). A tolerância é calculada em metros (haversine). Só existe o alvo Python.
