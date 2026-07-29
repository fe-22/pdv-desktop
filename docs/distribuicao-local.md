# Distribuicao Local do FTHEC ERP Enterprise

## Fluxo recomendado

1. Ajuste a versao em `pyproject.toml`, `src/app/core/config.py`, `FTHEC_ERP.spec`, `installer/FTHEC_ERP.iss` e `release/version.json`.
2. Gere o executavel:

```powershell
.\scripts\build_windows.ps1
```

Durante o build, o script regenera `release\seed\storage.db` com os clientes do banco ativo em
`%LOCALAPPDATA%\FTHEC ERP\storage.db`. Esse seed leva os logins e hashes de senha para instalacoes novas.
Se precisar usar outro banco como origem:

```powershell
.\scripts\build_windows.ps1 -SeedSourceDb "C:\caminho\storage.db"
```

3. Se o Inno Setup 6 estiver instalado, gere tambem o instalador:

```powershell
.\scripts\build_windows.ps1 -Installer
```

Se o executavel ja estiver atualizado e voce quiser apenas recriar o instalador:

```powershell
.\scripts\build_windows.ps1 -Installer -SkipBuild
```

4. Publique o instalador em GitHub Releases, Cloudflare R2/S3, site proprio ou uma pagina hospedada no Render.
5. Atualize `release/version.json` com a nova `version`, `download_url` e `sha256`.
6. Hospede o `version.json` em uma URL publica e configure `UPDATE_MANIFEST_URL` no ambiente ou no `.env` do pacote interno.

## Dados locais

O app salva dados persistentes em:

```text
%LOCALAPPDATA%\FTHEC ERP\
```

Arquivos principais:

```text
%LOCALAPPDATA%\FTHEC ERP\storage.db
%LOCALAPPDATA%\FTHEC ERP\settings.json
%LOCALAPPDATA%\FTHEC ERP\backups\
%LOCALAPPDATA%\FTHEC ERP\cloud_backups\
%LOCALAPPDATA%\FTHEC ERP\assets\custom_logo.png
```

Se existir um seed empacotado em `seed\storage.db`, o app usa esse banco para inicializar uma instalacao nova.
Em reinstalacoes, a migracao tambem mescla a tabela `clients` do seed por `login`, atualizando senha, status,
vencimento e licenca dos clientes ja existentes. Bancos legados como `storage.db` ou `test.db` continuam sendo
usados apenas para recuperar dados faltantes.

## Ativacao por link

No Command Center, ao cadastrar uma unidade, o sistema gera um link de ativacao e copia para a area de transferencia.
Esse link carrega os dados do perfil e o hash da senha inicial, mas nao carrega a senha em texto puro.
A chave curta da licenca, como `17D5-BF3C-10D8-7618`, identifica a licenca, mas nao ativa uma instalacao nova porque nao contem login nem hash da senha.

Fluxo:

1. Cadastre a unidade e defina a senha inicial.
2. Envie o link de ativacao para o cliente.
3. Informe a senha inicial por um canal separado.
4. Na outra maquina, o cliente instala o app, clica em `Ativar com link FTHEC`, cola o link completo e depois entra com login e senha.

Tambem e possivel reenviar o link pelo botao de corrente na lista de clientes.

Configure `ACTIVATION_BASE_URL` para apontar para a pagina real de instalacao. Configure `FTHEC_ACTIVATION_SECRET` com o mesmo valor no ambiente usado para gerar tokens e no app distribuido. Sem backend publico, o token nao e de uso unico; trate o link como uma credencial de ativacao.

## Atualizacao

O app consulta `UPDATE_MANIFEST_URL` na inicializacao. Exemplo de manifesto:

```json
{
  "version": "0.1.1",
  "download_url": "https://seu-dominio.com/FTHEC_ERP_Setup_0.1.1.exe",
  "sha256": "hash-do-instalador",
  "notes": "Correcoes e melhorias.",
  "mandatory": false
}
```

Quando `version` for maior que a versao instalada, o sistema mostra um aviso e abre o link de download.

## Assinatura

O executavel ainda nao esta assinado. Antes de distribuir em escala, compre um certificado de code signing e assine o `.exe`/instalador para reduzir alertas do Windows SmartScreen.
