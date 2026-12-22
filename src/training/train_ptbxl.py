"""Train PTB-XL models on the frozen official development folds."""

from src.training.prepared_training import launch_training, training_parser


def main():
    parser = training_parser("ptbxl", __doc__)
    parser.set_defaults(architecture="baseline")
    parser.add_argument("--limit", type=int, help="Run a non-serving smoke test on this many examples per partition")
    launch_training("ptbxl", parser.parse_args())


if __name__ == "__main__":
    main()
