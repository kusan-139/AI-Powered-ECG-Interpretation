"""Compatibility entry point for the official PTB-XL baseline trainer."""

from src.training.prepared_training import train_prepared
from src.training.train_ptbxl import main


def train(prepared, out_dir, *, epochs, batch_size=64, lr=0.001, seed=42, threads=2):
    return train_prepared(prepared, out_dir, dataset="ptbxl", architecture="baseline", epochs=epochs,
                          batch_size=batch_size, lr=lr, seed=seed, threads=threads)


if __name__ == "__main__":
    main()
