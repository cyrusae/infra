time_shutdown() {
  local ip=192.168.4.82 start last
  printf 'Press Return right as you confirm the reboot: '; read -r _
  start=$SECONDS; last=$SECONDS
  while ping -c 5 -i 0.5 -W 500 $ip >/dev/null 2>&1; do last=$SECONDS; done
  echo "Shut down after about $((last - start)) seconds"
  until ping -c 1 -W 500 $ip >/dev/null 2>&1; do sleep 1; done
  echo "Answering again after $((SECONDS - start)) seconds"
}
