@echo off
chcp 65001 >nul
cd /d "%~dp0.."

:menu
cls
echo ========================================================================
echo   SISTEMA DE PROSPECCAO ATIVA - MENU OPERACIONAL
echo ========================================================================
echo   [1] Inicializar banco SQLite vazio + carregar supressao
echo   [2] Configurar conta de e-mail (Zoho / Gmail / SMTP+IMAP)
echo   [3] Ver painel de acompanhamento no terminal
echo   [4] Ver previa de 3 e-mails (sem enviar)
echo   [5] Enviar e-mail de teste para voce mesmo
echo   [6] Sincronizar respostas e bounces (IMAP)
echo   [7] Ver follow-ups vencidos (previa)
echo   [8] Disparar follow-ups vencidos (ate 15, tempo aleatorio)
echo   [9] Disparar novos contatos (ate 35, tempo aleatorio 120s-240s)
echo  [10] Exportar tabela de acompanhamento Excel (CRM_Prospeccao.xlsx)
echo   [0] Sair
echo ========================================================================
set /p op="Escolha uma opcao: "

if "%op%"=="1" python banco\init_db.py & pause & goto menu
if "%op%"=="2" python envio\disparador_email.py --configurar & pause & goto menu
if "%op%"=="3" python envio\acompanhamento.py & pause & goto menu
if "%op%"=="4" python envio\disparador_email.py --preview 3 & pause & goto menu
if "%op%"=="5" (
    set /p dest="Digite seu e-mail para receber o teste: "
    python envio\disparador_email.py --teste "%dest%"
    pause
    goto menu
)
if "%op%"=="6" python envio\sincronizar_respostas.py --dias 14 & pause & goto menu
if "%op%"=="7" python envio\disparar_followup.py --ver & pause & goto menu
if "%op%"=="8" python envio\disparar_followup.py --disparar --limite 15 --min-delay 120 --max-delay 240 & pause & goto menu
if "%op%"=="9" python envio\disparador_email.py --disparar --limite 35 --min-delay 120 --max-delay 240 & pause & goto menu
if "%op%"=="10" python envio\exportar_crm.py & pause & goto menu
if "%op%"=="0" exit /b 0
goto menu
