@echo off
rem --== MOVE A RUNNING SYSMON TO THE NEXT MONITOR ==--
curl -s http://127.0.0.1:8790/api/next-monitor
