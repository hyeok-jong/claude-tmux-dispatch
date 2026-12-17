# Workers

| name | how to reach | tmux pane | folder | account / model |
|---|---|---|---|---|
| web | (this machine) | `web:0.0` | `~/code/web-app` | this machine's login |
| gpu | `ssh -o BatchMode=yes gpu-box` | `train:0.0` | `~/code/trainer` | server login |
| eval | `ssh -o BatchMode=yes gpu-box` → `docker exec -i eval-box` | `eval:0.0` | `/workspace/eval-suite` | container login |
