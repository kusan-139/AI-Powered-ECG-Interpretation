"""Train MIT-BIH models on the frozen primary patient development partitions."""

from src.training.prepared_training import launch_training, training_parser


def main():
    parser = training_parser("mitbih", __doc__)
    parser.set_defaults(architecture="cnn")
    parser.add_argument("--weighting", choices=("none", "inverse_sqrt_frequency"), default="none")
    parser.add_argument("--limit", type=int, help="Run a non-serving smoke test on this many examples per partition")
    launch_training("mitbih", parser.parse_args())


if __name__ == "__main__":
    main()
