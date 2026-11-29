#!/usr/bin/env bash
set -euo pipefail

research_python=${PYTHON_BIN:-python3.12}
research_venv=${1:-.research-venv}
"$research_python" -m venv "$research_venv"
"$research_venv/bin/python" -m pip install \
  numpy==2.5.4 scipy==1.18.1 scikit-learn==1.9.1 matplotlib==3.11.2 \
  joblib==1.6.0 cloudpickle==3.1.3 narwhals==2.29.0 threadpoolctl==3.6.0 \
  contourpy==1.4.0 cycler==0.12.1 fonttools==4.68.0 kiwisolver==1.5.1 \
  packaging==26.3 pillow==13.0.0 pyparsing==3.2.5 python-dateutil==2.9.0.post0 six==1.17.0
