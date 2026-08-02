import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI

from personalization.pipeline import ingest_firebase_export
from personalization.store import DEFAULT_DB_PATH, PersonalizationStore


def _remove_sqlite_files(db_path: str) -> None:
    """Xóa một SQLite sidecar cụ thể và hai file WAL/SHM kèm theo.

    Input: đường dẫn DB staging/đích đã xác định. Output: không có. Hàm chỉ
    dùng bởi luồng ``--replace`` để dọn file sidecar chatbot, không đụng JSON
    Firebase nguồn.
    """
    for suffix in ("", "-wal", "-shm"):
        path = Path(db_path + suffix)
        if path.exists():
            path.unlink()


def main() -> None:
    """Chạy CLI rebuild profile từ export Firebase do người vận hành cung cấp.

    Input: positional export path và các tùy chọn DB/model/batch/replace.
    Output: JSON thống kê in ra stdout; ``--replace`` build ở staging trước,
    chỉ thay DB hiện có khi toàn bộ LLM batch thành công.
    """
    parser = argparse.ArgumentParser(
        description=(
            "Build the chatbot personalization sidecar from an unchanged "
            "Firebase Realtime Database JSON export."
        )
    )
    parser.add_argument("export_path", help="Path to the existing Firebase JSON export")
    parser.add_argument(
        "--db",
        default=None,
        help="Optional SQLite sidecar path (default: personalization.db)",
    )
    parser.add_argument(
        "--model",
        default=os.getenv("PERSONALIZATION_MODEL", "gemini-3-flash-preview"),
        help="Gemini model used for structured historical extraction",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=25,
        help="Maximum recommendation rounds sent in one LLM batch",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="Clear only the derived sidecar before rebuilding",
    )
    args = parser.parse_args()

    load_dotenv()
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise SystemExit(
            "GOOGLE_API_KEY or GEMINI_API_KEY is required for LLM extraction"
        )
    os.environ["GOOGLE_API_KEY"] = api_key

    configured_path = (
        args.db
        or os.getenv("PERSONALIZATION_DB_PATH")
        or str(DEFAULT_DB_PATH)
    )
    target_path = str(Path(configured_path))
    staging_path = target_path + ".llm-staging"
    if args.replace:
        _remove_sqlite_files(staging_path)
        store = PersonalizationStore(staging_path)
    else:
        store = PersonalizationStore(target_path)

    llm = ChatGoogleGenerativeAI(
        model=args.model,
        temperature=0,
    )
    result = ingest_firebase_export(
        args.export_path,
        store,
        llm,
        model_version=args.model,
        batch_size=args.batch_size,
    )

    if args.replace:
        if result["extraction_errors"]:
            _remove_sqlite_files(staging_path)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            raise SystemExit(
                "LLM extraction failed; existing sidecar was left unchanged"
            )

        with store.connection() as connection:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        if Path(target_path).exists():
            target_store = PersonalizationStore(target_path)
            with target_store.connection() as connection:
                connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for suffix in ("-wal", "-shm"):
            side_file = Path(target_path + suffix)
            if side_file.exists():
                side_file.unlink()
        os.replace(staging_path, target_path)
        _remove_sqlite_files(staging_path)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
