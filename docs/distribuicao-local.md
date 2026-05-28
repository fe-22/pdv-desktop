# Distribuicao Local do FTHEC ERP

## Fluxo recomendado

1. Ajuste a versao em `pyproject.toml`, `src/app/core/config.py`, `FTHEC_ERP.spec`, `installer/FTHEC_ERP.iss` e `release/version.json`.
2. Gere o executavel:

```powershell
.\scripts\build_windows.ps1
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

Se existir um banco antigo na pasta do projeto, o app copia `storage.db` ou `test.db` para a pasta local na primeira execucao, desde que o novo banco ainda nao exista.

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
