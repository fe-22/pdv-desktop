# Manual de utilização — FTHEC ERP Enterprise

Versão do manual: 0.1.5  
Sistema: ERP / PDV Desktop Python

## 1. Visão geral

O FTHEC ERP Enterprise é um sistema desktop para operação de loja, com foco em:

- cadastro de produtos;
- controle de estoque;
- vendas no PDV;
- abertura e fechamento de caixa;
- carnê e recebimento de parcelas;
- vale crédito;
- troca e devolução;
- sangria;
- resumo de vendas do dia;
- relatórios financeiros e operacionais.

O sistema trabalha de forma local, usando banco de dados interno. Em caso de atualização pelo instalador, o banco atual é preservado e um backup é criado antes da instalação.

## 2. Acesso ao sistema

1. Abra o sistema pelo atalho do Windows ou pelo executável `FTHEC_ERP.exe`.
2. Informe o usuário e a senha cadastrados.
3. Após o login, o menu principal será exibido conforme o perfil do usuário.

Observação: algumas funções podem depender do perfil do usuário, principalmente funções administrativas, aprovação de carnê e fechamento com diferença.

## 3. Cadastro de produtos

Use o módulo de produtos para cadastrar, editar e consultar mercadorias.

### 3.1 Novo produto

1. Acesse `Produtos`.
2. Clique em `Novo produto`.
3. Preencha os dados principais:
   - descrição;
   - SKU;
   - código de barras;
   - NCM, quando aplicável;
   - categoria;
   - marca;
   - coleção;
   - atributos.
4. Preencha os preços:
   - preço de custo;
   - preço de venda;
   - estoque mínimo;
   - estoque atual.
5. Se o produto tiver controle por cor e tamanho, marque `Controlar estoque por cor e tamanho`.
6. Informe as cores e tamanhos.
7. Clique em `Montar grade`.
8. Ajuste o estoque de cada combinação.
9. Clique em `Salvar`.

### 3.2 Produto com grade

Use grade quando o mesmo produto possuir variações, por exemplo:

- Preto / P;
- Preto / M;
- Azul / G.

Cada linha da grade representa uma posição de estoque. O estoque total do produto será calculado pela soma das linhas.

### 3.3 Foto do produto

1. No cadastro de produto, clique em `Selecionar foto`.
2. Escolha a imagem no computador.
3. Salve o produto.

## 4. PDV / Caixa

O PDV é usado para registrar vendas, receber pagamentos, emitir cupom e controlar o caixa.

### 4.1 Abrir caixa

1. No PDV, clique em `Abrir caixa`.
2. Confirme o operador.
3. Informe o valor inicial em dinheiro.
4. Clique em `Abrir`.

O sistema exibirá o caixa aberto, operador, data/hora e saldo inicial.

### 4.2 Buscar produto

Você pode localizar produtos por:

- nome;
- SKU;
- código de barras.

Digite no campo `Buscar produto` e pressione `Enter` para adicionar o item selecionado ao carrinho.

### 4.3 Leitor de código de barras

1. Clique no campo `Leitor código de barras`.
2. Bipe o código.
3. Pressione `Enter`, se necessário.

O produto será localizado e adicionado ao carrinho.

### 4.4 Quantidade ao adicionar

Antes de adicionar o produto, informe a quantidade no campo `Qtd ao adicionar`.

### 4.5 Produto sem cadastro

Use essa função quando precisar vender um item avulso que ainda não está cadastrado.

Atalho: `F8`

Passos:

1. Clique em `Produto sem cadastro (F8)` ou pressione `F8`.
2. Informe a descrição.
3. Informe a quantidade.
4. Informe o preço unitário.
5. Clique em `Adicionar`.

Importante: produto sem cadastro não movimenta estoque.

### 4.6 Consulta de preço

Atalho: `F4`

Use para consultar rapidamente o preço de um produto sem adicioná-lo ao carrinho.

### 4.7 Finalizar venda

1. Adicione os produtos ao carrinho.
2. Selecione o cliente, se necessário.
3. Escolha a forma de pagamento:
   - dinheiro;
   - pix;
   - cartão;
   - carnê;
   - vale crédito.
4. Confira o total.
5. Clique em `Finalizar venda`.
6. Confirme se deseja imprimir o cupom.

## 5. Formas de pagamento

### 5.1 Dinheiro

1. Selecione `Dinheiro`.
2. Informe o valor recebido.
3. O sistema calcula o troco.
4. Finalize a venda.

### 5.2 Pix e cartão

1. Selecione `Pix` ou `Cartão`.
2. Finalize a venda.

### 5.3 Carnê

1. Selecione `Carnê`.
2. Selecione ou cadastre o cliente.
3. Informe a quantidade de parcelas.
4. Informe juros, se houver.
5. O sistema exibirá o valor da parcela.
6. Finalize a venda.

O sistema gera as parcelas no financeiro.

### 5.4 Vale crédito

1. Clique em `Vale crédito`.
2. Selecione um crédito do cliente ou informe o código.
3. Confirme o uso.
4. Finalize a venda.

Se o vale tiver saldo maior que a venda, o sistema poderá gerar um novo vale com o saldo restante.

## 6. Caixa

### 6.1 Resumo do dia

Clique em `Resumo do dia` para imprimir o resumo do que o operador passou no caixa no dia atual.

O resumo apresenta:

- operador;
- data;
- quantidade de vendas/operações;
- total por forma de pagamento;
- produtos vendidos;
- vendas registradas no dia;
- entradas de caixa;
- sangrias.

### 6.2 Sangria

Use sangria para registrar retirada de dinheiro do caixa.

Passos:

1. Clique em `Sangria`.
2. Informe o valor retirado.
3. Informe o motivo.
4. Confirme.
5. O sistema imprime um comprovante de sangria.

A sangria reduz o valor esperado em dinheiro no fechamento do caixa.

### 6.3 Entrada de despesas

Use `Entrada de despesas` para registrar despesas ou compras manuais relacionadas à operação.

### 6.4 Fechar caixa

1. Clique em `Fechar caixa`.
2. Confira operador e vendas registradas.
3. Informe o valor contado em caixa.
4. Se houver diferença, informe o gerente responsável.
5. Clique em `Fechar`.
6. O sistema imprime o comprovante de fechamento.

O fechamento considera:

- saldo inicial;
- vendas em dinheiro;
- entradas de caixa;
- sangrias;
- valor contado;
- diferença.

## 7. Troca e devolução

### 7.1 Devolução de venda comum

Para pagamentos diferentes de carnê, o sistema gera vale crédito.

Passos:

1. No PDV, clique em `Troca/Devolução`.
2. Localize a venda.
3. Selecione os itens devolvidos.
4. Informe a quantidade.
5. Informe o motivo.
6. Confirme.
7. O sistema devolve o item ao estoque.
8. O sistema gera e imprime o vale crédito.

### 7.2 Devolução de venda no carnê

Quando a venda original foi no carnê:

- o produto volta ao estoque;
- o sistema não gera vale crédito;
- o valor devolvido baixa parcelas em aberto da venda;
- o sistema imprime comprovante de devolução com baixa no carnê.

A baixa começa pelas parcelas mais antigas.

### 7.3 Troca de item

Use a função de troca quando o cliente substituir um produto por outro.

O sistema:

- devolve o item antigo ao estoque;
- baixa o item novo do estoque;
- registra a diferença de valor, quando houver.

## 8. Financeiro e carnê

### 8.1 Consultar parcelas em aberto

Acesse o módulo financeiro para visualizar parcelas de carnê em aberto.

A tela apresenta:

- cliente;
- venda;
- parcela;
- vencimento;
- dias de atraso;
- valor;
- status;
- observação.

### 8.2 Consulta por cliente

No financeiro, use o campo `Consultar cliente`.

Digite parte do nome do cliente para filtrar as parcelas em aberto.

O sistema mostra o resumo da consulta:

- quantidade de parcelas abertas;
- quantidade vencida;
- quantidade de clientes encontrados;
- total em aberto.

### 8.3 Registrar pagamento de parcela

1. Selecione a parcela.
2. Clique em `Registrar recebimento da parcela`.
3. Informe o valor pago.
4. Confirme.
5. O sistema atualiza a parcela como:
   - `paid`, quando quitada;
   - `partial`, quando o pagamento for parcial.
6. O sistema imprime comprovante do pagamento.

O comprovante mostra:

- cliente;
- venda;
- parcela paga;
- valor pago;
- saldo restante da parcela;
- quantidade de parcelas que o cliente ainda deve;
- total em aberto do cliente.

## 9. Clientes

No cadastro de clientes é possível registrar dados do cliente e limite de carnê.

Para vendas no carnê, selecione o cliente antes de finalizar a venda.

Clientes sem limite ou acima do limite podem exigir aprovação, conforme a política configurada no sistema.

## 10. Consignação

Use consignação para controlar produtos enviados a revendedores.

Fluxo básico:

1. Selecione o cliente/revendedor.
2. Adicione os produtos consignados.
3. Controle devoluções ou vendas dos itens consignados.
4. O sistema atualiza estoque conforme a operação.

## 11. Delivery

Quando a venda for delivery:

1. Selecione o tipo de venda como `Delivery`.
2. Informe cliente.
3. Informe telefone, endereço, referência e transportador.
4. Informe frete, se houver.
5. Finalize a venda.
6. O sistema pode imprimir etiqueta de delivery.

## 12. Relatórios e dashboard

O sistema possui telas de acompanhamento para:

- produtos cadastrados;
- estoque total;
- produtos com estoque baixo;
- giro de estoque;
- lucro mensal;
- inadimplência;
- compras no carnê;
- histórico de vendas.

Use esses relatórios para conferência diária e acompanhamento da operação.

## 13. Impressão

O sistema pode imprimir:

- cupom de venda;
- comprovante de vale crédito;
- comprovante de vale presente;
- comprovante de devolução no carnê;
- comprovante de pagamento de carnê;
- resumo de vendas do dia;
- comprovante de sangria;
- fechamento de caixa;
- etiqueta de produto;
- etiqueta de delivery.

Se nenhuma impressora estiver instalada, o sistema salva o comprovante em arquivo `.txt` na pasta de cupons/backups.

## 14. Atualização do sistema

Para atualizar usando o instalador:

1. Feche o sistema.
2. Execute o instalador mais recente.
3. Siga as etapas na tela.
4. Abra o sistema novamente.

Durante a instalação, o instalador tenta fechar o aplicativo aberto e cria backup do banco antes da atualização.

## 15. Boas práticas operacionais

- Abra o caixa antes de iniciar vendas.
- Confira o operador ao abrir o caixa.
- Use sangria sempre que retirar dinheiro.
- Use resumo do dia para conferência parcial.
- Faça fechamento ao encerrar o turno.
- Cadastre produtos antes da venda sempre que possível.
- Use produto sem cadastro apenas para itens avulsos ou emergenciais.
- Para carnê, sempre selecione o cliente correto.
- Em devoluções, confira se a venda original foi no carnê ou em outro pagamento.
- Mantenha backups atualizados.

## 16. Problemas comuns

### Produto não aparece na busca

Verifique:

- se o produto foi cadastrado;
- se o nome/SKU/código está correto;
- se a tela foi atualizada.

### Estoque insuficiente

O sistema bloqueia venda de produto cadastrado quando não há estoque suficiente.

Soluções:

- ajuste o estoque;
- confira a grade de cor/tamanho;
- use produto sem cadastro somente se for uma venda avulsa sem controle de estoque.

### Não consigo vender no carnê

Verifique:

- se o cliente foi selecionado;
- se o cliente possui limite de carnê;
- se existe débito vencido;
- se é necessária aprovação de gerente.

### Impressora não encontrada

Quando não houver impressora instalada, o sistema salva o comprovante em arquivo.

Verifique:

- impressora instalada no Windows;
- impressora padrão;
- conexão USB/rede;
- permissões do sistema.

### Caixa com diferença

Se o fechamento tiver diferença, confira:

- vendas em dinheiro;
- sangrias;
- entradas;
- trocos;
- valor inicial;
- valor contado.

Diferenças podem exigir gerente.

## 17. Rotina sugerida de operação

### Início do dia

1. Abrir o sistema.
2. Abrir caixa.
3. Conferir operador.
4. Informar saldo inicial.
5. Atualizar produtos, se necessário.

### Durante o dia

1. Registrar vendas.
2. Emitir cupons.
3. Registrar sangrias.
4. Consultar resumo do dia.
5. Registrar pagamentos de carnê.
6. Registrar trocas/devoluções quando necessário.

### Final do dia

1. Conferir resumo do dia.
2. Contar dinheiro.
3. Fechar caixa.
4. Imprimir fechamento.
5. Fazer backup, se necessário.

