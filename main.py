from pathlib import Path

from finsight.ingestion.sec_loader import describe_xbrl_relationships, get_quarter_directories, load_sec_table


def main() -> None:
    root = Path(__file__).resolve().parent
    quarters = get_quarter_directories(root)
    print(f"Detected SEC quarter directories: {len(quarters)}")

    if not quarters:
        raise FileNotFoundError("No SEC quarter folders were found under the repository root.")

    sample_sub = load_sec_table(quarters[0] / "sub.txt", nrows=3)
    print("SUB columns:", sample_sub.columns.tolist())
    print("NUM key relationship:", describe_xbrl_relationships()["NUM"]["key"])
    print("Sample first filing:")
    print(sample_sub.head(1).to_dict(orient="records")[0])


if __name__ == "__main__":
    main()
