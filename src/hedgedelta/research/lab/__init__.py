"""The Lab of HedgeDelta Research: write a predictor in Python, C, C++ or Rust, test it on past prices, and simulate what may come.

data.py      picks the shares and the figures, and writes them day by day into one file
languages.py builds a program around the code of the user, and runs it
engine.py    buys and sells by the predictions, counts the costs, and compares with luck
simulate.py  many possible futures of a share or of a tested predictor
examples/    predictors to start from, the same ones in each language
harness/     the part of the program that reads the days and asks the predictor

The predictor is a function that gets everything known up to one evening for one share, and says how much it expects the price to change.
It cannot see later days by mistake: they are still in the file, and are read only after it has answered."""
