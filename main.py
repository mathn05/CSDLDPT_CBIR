"""Launch the flower retrieval app, query an image, or rebuild its gallery."""
import argparse
import subprocess
import sys
from contextlib import closing
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Truy vấn ảnh hoa theo nội dung")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--app", action="store_true", help="Mở giao diện truy vấn")
    mode.add_argument("--index", action="store_true", help="Lập chỉ mục và đồng bộ PostgreSQL")
    mode.add_argument("--search", type=Path, metavar="ẢNH", help="Truy vấn một ảnh từ dòng lệnh")
    parser.add_argument("--migrate", action="store_true", help="Chuyển 7 bảng sang 2 bảng sau khi sao lưu")
    args = parser.parse_args()
    if args.migrate and not args.index:
        parser.error("--migrate requires --index")

    if args.index:
        from flower_cbir.services.database import FlowerDatabase
        from flower_cbir.services.index_dataset import build_index

        data = build_index()
        with closing(FlowerDatabase()) as database:
            print(database.publish_index(data, migrate=args.migrate))
    elif args.search:
        from flower_cbir.services.search import FlowerSearchEngine

        if not args.search.is_file():
            parser.error(f"Không tìm thấy ảnh {args.search}")
        result = FlowerSearchEngine().search(args.search)
        print("Mask:", result["query_info"]["segmentation"]["method"])
        for item in result["results"]:
            print(f"{item['rank']}. {item['filename']}  D={item['distance']:.5f}  S={item['similarity']:.2%}")
    else:
        app = Path(__file__).resolve().parent / "flower_cbir" / "app.py"
        raise SystemExit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(app)]))


if __name__ == "__main__":
    main()
