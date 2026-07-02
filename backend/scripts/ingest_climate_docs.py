import argparse
import sys
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app.services.rag_ingestion import (  # noqa: E402
    INDEX_PATH,
    RAW_DIR,
    ingest_climate_documents,
)
from app.services.rag_vector_store import DEFAULT_VECTOR_STORE_PATH  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ingest local trusted climate documents into chunk and vector indexes.",
    )
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=RAW_DIR,
        help="Directory containing .txt, .md, or optional .pdf climate documents.",
    )
    parser.add_argument(
        "--index-output",
        type=Path,
        default=INDEX_PATH,
        help="Output JSON chunk index.",
    )
    parser.add_argument(
        "--vector-output",
        type=Path,
        default=DEFAULT_VECTOR_STORE_PATH,
        help="Output local vector-store JSON.",
    )
    parser.add_argument(
        "--chunk-words",
        type=int,
        default=160,
        help="Approximate words per chunk.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = ingest_climate_documents(
        raw_dir=args.raw_dir,
        index_output_path=args.index_output,
        vector_output_path=args.vector_output,
        chunk_words=args.chunk_words,
    )

    print("Ingested climate documents for RAG.")
    for key, value in result.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
