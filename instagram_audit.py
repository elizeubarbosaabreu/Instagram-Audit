#!/usr/bin/python3

"""
Instagram Follower Audit
========================
Verifica quem você segue mas não te segue de volta.
Classifica em:
- amigos
- conta profissional
- lista negra (+ unfollow)

Agora com:
✅ Continuação automática da última sessão
✅ Checkpoint persistente
✅ Limite de unfollow configurável
✅ Pausas de segurança
✅ Cancelamento seguro via Ctrl+C

Uso:
  1. Copie .env.example para .env
  2. Configure usuário e senha
  3. pip install instagrapi python-dotenv
  4. python instagram_audit.py
"""

import os
import sys
import time
import random
import signal
import threading

from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

try:
    from instagrapi import Client
    from instagrapi.exceptions import (
        TwoFactorRequired,
        ChallengeRequired,
        BadPassword,
        UserNotFound,
        ClientError
    )

except ImportError:
    print("Dependência faltando.")
    print("Execute:")
    print("pip install instagrapi python-dotenv")
    sys.exit(1)

# ─────────────────────────────────────────────
# Cancelamento via Ctrl+C
# ─────────────────────────────────────────────

cancel_event = threading.Event()

def _sigint_handler(sig, frame):
    print("\n\n⛔ Ctrl+C detectado — encerrando com segurança...\n")
    cancel_event.set()

signal.signal(signal.SIGINT, _sigint_handler)

# ─────────────────────────────────────────────
# Arquivos
# ─────────────────────────────────────────────

OUTPUT_DIR = Path(".")

PROGRESS_FILE = Path(".last_processed")
PROCESSED_IDS_FILE = Path(".processed_ids")

# ─────────────────────────────────────────────
# Utilidades
# ─────────────────────────────────────────────

def log(msg: str):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)

def human_delay(min_s: float = 8, max_s: float = 20):

    if cancel_event.is_set():
        return

    t = random.uniform(min_s, max_s)

    # pequenas pausas extras aleatórias
    if random.random() < 0.15:
        t += random.uniform(5, 15)

    log(f"⏳ Aguardando {t:.1f}s...")

    deadline = time.time() + t

    while time.time() < deadline:

        if cancel_event.is_set():
            return

        time.sleep(0.2)

def append_to_file(filename: str, line: str):

    with open(OUTPUT_DIR / filename, "a", encoding="utf-8") as f:
        f.write(line + "\n")

def write_header(filename: str, title: str):

    path = OUTPUT_DIR / filename

    if not path.exists():

        with open(path, "w", encoding="utf-8") as f:

            f.write(f"# {title}\n")
            f.write(
                f"# Gerado em: "
                f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            )

            f.write("# " + "─" * 50 + "\n\n")

# ─────────────────────────────────────────────
# Checkpoint
# ─────────────────────────────────────────────

def save_progress(username: str):

    with open(PROGRESS_FILE, "w", encoding="utf-8") as f:
        f.write(username)

def load_progress():

    if PROGRESS_FILE.exists():
        return PROGRESS_FILE.read_text(
            encoding="utf-8"
        ).strip()

    return None

def clear_progress():
    PROGRESS_FILE.unlink(missing_ok=True)

# ─────────────────────────────────────────────
# IDs processados
# ─────────────────────────────────────────────

def load_processed_ids():

    if not PROCESSED_IDS_FILE.exists():
        return set()

    with open(PROCESSED_IDS_FILE, "r", encoding="utf-8") as f:
        return set(line.strip() for line in f)

def save_processed_id(user_id: str):

    with open(PROCESSED_IDS_FILE, "a", encoding="utf-8") as f:
        f.write(str(user_id) + "\n")

# ─────────────────────────────────────────────
# Login
# ─────────────────────────────────────────────

def ler_codigo_2fa() -> str:

    try:
        import termios

        fd = sys.stdin.fileno()

        attrs = termios.tcgetattr(fd)

        attrs[3] |= termios.ECHO | termios.ICANON

        termios.tcsetattr(
            fd,
            termios.TCSADRAIN,
            attrs
        )

    except Exception:
        pass

    print(
        "📱 Digite o código 2FA e pressione Enter: ",
        end="",
        flush=True
    )

    return sys.stdin.readline().strip()

def login(username: str, password: str) -> Client:

    cl = Client()

    cl.delay_range = [3, 7]

    session_file = Path(f".session_{username}.json")

    # reutilizar sessão
    if session_file.exists():

        log("📂 Sessão encontrada — tentando reutilizar...")

        try:

            cl.load_settings(session_file)

            cl.login(username, password)

            cl.get_timeline_feed()

            log("✅ Sessão reutilizada com sucesso!")

            return cl

        except Exception:

            log("⚠️ Sessão expirada — novo login necessário")

            session_file.unlink(missing_ok=True)

            cl = Client()

            cl.delay_range = [3, 7]

    # login normal
    log("🔐 Fazendo login no Instagram...")

    try:

        cl.login(username, password)

    except TwoFactorRequired:

        code = ler_codigo_2fa()

        try:

            cl.login(
                username,
                password,
                verification_code=code
            )

        except TwoFactorRequired:

            log("❌ Código 2FA inválido")

            sys.exit(1)

    except ChallengeRequired:

        log(
            "⚠️ Desafio de segurança detectado.\n"
            "Resolva no app do Instagram."
        )

        sys.exit(1)

    except BadPassword:

        log("❌ Usuário ou senha incorretos.")

        sys.exit(1)

    cl.dump_settings(session_file)

    log("✅ Login realizado e sessão salva!")

    return cl

# ─────────────────────────────────────────────
# Conta profissional
# ─────────────────────────────────────────────

def is_business_account(user_info) -> bool:

    return bool(
        getattr(user_info, 'is_business', False)
        or getattr(user_info, 'is_professional_account', False)
        or getattr(user_info, 'account_type', None) in (2, 3)
    )

# ─────────────────────────────────────────────
# Auditoria
# ─────────────────────────────────────────────

def run_audit(
    cl: Client,
    unfollow_limit: int,
    delay_min: float,
    delay_max: float
):

    try:
        me = cl.account_info()

    except Exception:
        me = cl.user_info_v1(cl.user_id)

    log(f"👤 Conta: @{me.username}")

    try:

        me_v1 = cl.user_info_v1(cl.user_id)

        log(
            f"Seguindo: {me_v1.following_count} | "
            f"Seguidores: {me_v1.follower_count}"
        )

    except Exception:
        log("Contadores indisponíveis")

    print()

    write_header(
        "amigos.txt",
        "Amigos — seguem de volta"
    )

    write_header(
        "conta_profissional.txt",
        "Contas profissionais"
    )

    write_header(
        "lista_negra.txt",
        "Lista negra"
    )

    # carregar checkpoint
    last_processed = load_progress()

    processed_ids = load_processed_ids()

    if last_processed:

        log(
            f"▶️ Continuando a partir de "
            f"@{last_processed}"
        )

    # ─────────────────────────────────────────
    # listas
    # ─────────────────────────────────────────

    log("📋 Buscando quem você segue...")

    human_delay(12, 20)

    if cancel_event.is_set():
        return

    following = cl.user_following(
        cl.user_id,
        amount=0
    )

    log(f"→ {len(following)} contas seguidas")

    human_delay(15, 25)

    if cancel_event.is_set():
        return

    log("📋 Buscando seguidores...")

    followers = cl.user_followers(
        cl.user_id,
        amount=0
    )

    log(f"→ {len(followers)} seguidores")

    print()

    followers_ids = set(followers.keys())

    unfollowed_count = 0

    processed = 0

    total = len(following)

    resume_found = last_processed is None

    # ─────────────────────────────────────────
    # loop principal
    # ─────────────────────────────────────────

    for user_id, user in following.items():

        if cancel_event.is_set():
            break

        username = user.username

        # retomar do checkpoint
        if not resume_found:

            if username == last_processed:
                resume_found = True

            continue

        # já processado anteriormente
        if str(user_id) in processed_ids:
            continue

        processed += 1

        save_progress(username)

        save_processed_id(user_id)

        log(f"[{processed}/{total}] @{username}")

        # segue de volta
        if user_id in followers_ids:

            log("✅ Segue de volta")

            append_to_file(
                "amigos.txt",
                f"@{username}"
            )

            human_delay(
                delay_min * 0.25,
                delay_max * 0.25
            )

            continue

        # delay antes da api privada
        human_delay(
            delay_min * 0.6,
            delay_max * 0.6
        )

        if cancel_event.is_set():
            break

        # buscar detalhes
        try:

            info = cl.user_info_v1(user_id)

        except UserNotFound:

            log("⚠️ Conta não encontrada")

            continue

        except ClientError as e:

            log(f"⚠️ Erro: {e}")

            human_delay(delay_min, delay_max)

            continue

        # conta profissional
        if is_business_account(info):

            log("🏢 Conta profissional")

            entry = (
                f"@{username}"
                f" | seguidores: {info.follower_count}"
                f" | {info.external_url or 'sem link'}"
            )

            append_to_file(
                "conta_profissional.txt",
                entry
            )

            human_delay(
                delay_min * 0.5,
                delay_max * 0.5
            )

        # conta pessoal
        else:

            log("🔴 Não segue de volta")

            entry = (
                f"@{username}"
                f" | seguidores: {info.follower_count}"
                f" | posts: {info.media_count}"
            )

            append_to_file(
                "lista_negra.txt",
                entry
            )

            # unfollow
            if unfollowed_count < unfollow_limit:

                human_delay(
                    delay_min,
                    delay_max
                )

                if cancel_event.is_set():
                    break

                try:

                    cl.user_unfollow(user_id)

                    unfollowed_count += 1

                    log(
                        f"✂️ Unfollow realizado "
                        f"({unfollowed_count}/{unfollow_limit})"
                    )

                    # pausa longa de segurança
                    if unfollowed_count % 25 == 0:

                        log(
                            "😴 Pausa longa "
                            "de segurança..."
                        )

                        human_delay(120, 300)

                except ClientError as e:

                    log(f"⚠️ Falha no unfollow: {e}")

            else:

                log(
                    f"⏸️ Limite de "
                    f"{unfollow_limit} atingido"
                )

        human_delay(delay_min, delay_max)

    # ─────────────────────────────────────────
    # finalização
    # ─────────────────────────────────────────

    if not cancel_event.is_set():

        clear_progress()

        PROCESSED_IDS_FILE.unlink(
            missing_ok=True
        )

    print()
    print("─" * 52)

    log("📊 RESUMO")

    print(f"Processados : {processed}/{total}")
    print(f"Unfollows   : {unfollowed_count}")

    print(
        "Arquivos    : "
        "amigos.txt | "
        "conta_profissional.txt | "
        "lista_negra.txt"
    )

    print("─" * 52)

    if cancel_event.is_set():

        print("⚠️ Execução interrompida")

    else:

        print("✅ Auditoria concluída")

# ─────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────

def main():

    load_dotenv()

    username = os.getenv(
        "INSTAGRAM_USERNAME",
        ""
    ).strip()

    password = os.getenv(
        "INSTAGRAM_PASSWORD",
        ""
    ).strip()

    if not username or not password:

        print(
            "❌ Configure INSTAGRAM_USERNAME "
            "e INSTAGRAM_PASSWORD no .env"
        )

        sys.exit(1)

    # CONFIGURAÇÕES
    unfollow_limit = int(
        os.getenv("UNFOLLOW_LIMIT", "250")
    )

    delay_min = float(
        os.getenv("DELAY_MIN", "20")
    )

    delay_max = float(
        os.getenv("DELAY_MAX", "45")
    )

    print("╔══════════════════════════════════════════════╗")
    print("║      Instagram Follower Audit 🔍            ║")
    print("╠══════════════════════════════════════════════╣")
    print(f"║ Conta          : @{username:<26}║")
    print(f"║ Limite unfollow: {unfollow_limit:<27}║")
    print(f"║ Delay          : {delay_min:.0f}-{delay_max:.0f}s                  ║")
    print("╠══════════════════════════════════════════════╣")
    print("║ Ctrl+C para cancelar com segurança          ║")
    print("╚══════════════════════════════════════════════╝")

    print()

    try:

        cl = login(username, password)

        if cancel_event.is_set():
            return

        human_delay(5, 10)

        run_audit(
            cl,
            unfollow_limit,
            delay_min,
            delay_max
        )

    except KeyboardInterrupt:

        cancel_event.set()

        print("\n⛔ Interrompido")

    except Exception as e:

        log(f"❌ Erro inesperado: {e}")

        import traceback

        traceback.print_exc()

    finally:

        cancel_event.set()

# ─────────────────────────────────────────────

if __name__ == "__main__":
    main()