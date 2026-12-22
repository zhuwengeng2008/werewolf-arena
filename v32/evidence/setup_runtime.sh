#!/bin/bash
set -e
R=/tmp/v311
P=/tmp/review31/Python-3.9.25
cd "$P"
mkdir -p "$R/ffi"; dpkg-deb -x "$R/deps/libffi-dev.deb" "$R/ffi"
F="$R/ffi/usr"
D=$(find build -maxdepth 1 -type d -name 'lib.*' | head -1)
gcc -shared -fPIC -O2 -Wall -DPy_BUILD_CORE_MODULE -DHAVE_FFI_PREP_CIF_VAR=1 -DHAVE_FFI_PREP_CLOSURE_LOC=1 -DHAVE_FFI_CLOSURE_ALLOC=1 -I. -IInclude -IInclude/internal -I"$F/include/x86_64-linux-gnu" Modules/_ctypes/{_ctypes,callbacks,callproc,stgdict,cfield}.c "$F/lib/x86_64-linux-gnu/libffi_pic.a" -ldl -o "$D/_ctypes.cpython-39-x86_64-linux-gnu.so"
./python -c 'import ctypes,ssl,sys;print(sys.version);print(ctypes.__file__)'
export PYTHONUSERBASE="$R/userbase"
./python -m ensurepip --user
./python -m pip install --user --no-index --find-links "$R/deps" setuptools==75.8.2 wheel==0.45.1
./python -m pip install --user --no-index --find-links "$R/deps" --no-build-isolation -r "$R/requirements.txt"
./python -m pip check
./python -c 'from importlib.metadata import version;print("SDK",version("werewolf-agent-build-sdk"));import numpy,scipy,sklearn,fastapi,httpx;print(numpy.__version__,scipy.__version__,sklearn.__version__,fastapi.__version__,httpx.__version__)'
