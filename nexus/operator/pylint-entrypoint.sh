#!/bin/bash

export PYTHONPATH="/app/nexus/operator:/app"
pylint nexus_operator --output /tmp/pylint.txt
