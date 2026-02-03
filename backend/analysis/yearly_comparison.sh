#!/bin/bash
# Year-by-year comparison: Buy&Hold vs EMA gate vs thermocap p70
# Uses trade-deep-dive which includes stop loss simulation

echo "============================================================================================================="
echo "  YEAR-BY-YEAR COMPARISON — BTC/USDT — Hybrid daily+12h EMA 9/21 + BB>0.85 + 5% Stop"
echo "============================================================================================================="
echo ""

YEARS="2017-09-01:2017-12-31 2018-01-01:2018-12-31 2019-01-01:2019-12-31 2020-01-01:2020-12-31 2021-01-01:2021-12-31 2022-01-01:2022-12-31 2023-01-01:2023-12-31 2024-01-01:2024-12-31 2025-01-01:2026-01-31"

printf "  %-6s  |  %-28s  |  %-28s  |  %-28s\n" "Year" "Buy & Hold" "EMA gate -0.002 + 5% stop" "thermocap p70 + 5% stop"
printf "  %-6s  |  %8s  %8s  %8s  |  %8s  %8s  %8s  |  %8s  %8s  %8s\n" "" "Return" "MaxDD" "Trades" "Return" "MaxDD" "Trades" "Return" "MaxDD" "Trades"
echo "  --------+-------------------------------+-------------------------------+-------------------------------"

for RANGE in $YEARS; do
    START=$(echo $RANGE | cut -d: -f1)
    END=$(echo $RANGE | cut -d: -f2)
    YEAR=$(echo $START | cut -d- -f1)

    # Buy & hold
    BH=$(python3 -c "
import asyncio
from datetime import datetime, timezone
from ktb.config.settings import Settings
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text

async def main():
    s = Settings()
    engine = create_async_engine(s.database_url)
    async_session = sessionmaker(engine, class_=AsyncSession)
    async with async_session() as session:
        start = datetime.fromisoformat('${START}').replace(tzinfo=timezone.utc)
        end = datetime.fromisoformat('${END}').replace(tzinfo=timezone.utc)
        r1 = await session.execute(text('SELECT close FROM candles WHERE symbol=:s AND timeframe=:t AND timestamp>=:st ORDER BY timestamp ASC LIMIT 1'),
            {'s':'BTC/USDT','t':'5m','st':start})
        r2 = await session.execute(text('SELECT close FROM candles WHERE symbol=:s AND timeframe=:t AND timestamp<=:e ORDER BY timestamp DESC LIMIT 1'),
            {'s':'BTC/USDT','t':'5m','e':end})
        f = r1.fetchone()
        l = r2.fetchone()
        if f and l:
            p1,p2 = float(f[0]),float(l[0])
            ret = (p2-p1)/p1*100
            # MaxDD via daily samples
            r3 = await session.execute(text('''
                SELECT close FROM candles WHERE symbol=:s AND timeframe=:t AND timestamp>=:st AND timestamp<=:e ORDER BY timestamp ASC
            '''), {'s':'BTC/USDT','t':'5m','st':start,'e':end})
            rows = r3.fetchall()
            peak=float(rows[0][0]); mdd=0.0
            for i in range(0,len(rows),288):
                p=float(rows[i][0])
                if p>peak: peak=p
                dd=(p-peak)/peak*100
                if dd<mdd: mdd=dd
            print(f'{ret:.1f}|{mdd:.1f}|0')
    await engine.dispose()
asyncio.run(main())
" 2>/dev/null)

    BH_RET=$(echo $BH | cut -d'|' -f1)
    BH_DD=$(echo $BH | cut -d'|' -f2)

    # EMA gate - extract 5% stop line
    EMA_OUT=$(python -m ktb.cli trade-deep-dive --threshold -0.002 --start-date $START --end-date $END 2>&1 | grep "5%")
    EMA_RET=$(echo "$EMA_OUT" | awk '{print $3}' | tr -d '%')
    EMA_DD=$(echo "$EMA_OUT" | awk '{print $4}' | tr -d '%')
    EMA_TRADES=$(echo "$EMA_OUT" | awk '{print $5}')

    # Thermocap p70 gate - extract 5% stop line
    THERMO_OUT=$(python -m ktb.cli trade-deep-dive --gate-type cycle --cycle-indicator thermocap_multiple --cycle-percentile 70 --start-date $START --end-date $END 2>&1 | grep "5%")
    THERMO_RET=$(echo "$THERMO_OUT" | awk '{print $3}' | tr -d '%')
    THERMO_DD=$(echo "$THERMO_OUT" | awk '{print $4}' | tr -d '%')
    THERMO_TRADES=$(echo "$THERMO_OUT" | awk '{print $5}')

    printf "  %-6s  |  %+7s%%  %7s%%  %7s  |  %+7s%%  %7s%%  %7s  |  %+7s%%  %7s%%  %7s\n" \
        "$YEAR" "$BH_RET" "$BH_DD" "-" "$EMA_RET" "$EMA_DD" "$EMA_TRADES" "$THERMO_RET" "$THERMO_DD" "$THERMO_TRADES"
done

echo "  --------+-------------------------------+-------------------------------+-------------------------------"

# Full period
echo ""
echo "  Running full period 2017-09-01 to 2026-01-31..."
BH_FULL=$(python3 -c "
import asyncio
from datetime import datetime, timezone
from ktb.config.settings import Settings
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text

async def main():
    s = Settings()
    engine = create_async_engine(s.database_url)
    async_session = sessionmaker(engine, class_=AsyncSession)
    async with async_session() as session:
        start = datetime(2017,9,1,tzinfo=timezone.utc)
        end = datetime(2026,1,31,tzinfo=timezone.utc)
        r1 = await session.execute(text('SELECT close FROM candles WHERE symbol=:s AND timeframe=:t AND timestamp>=:st ORDER BY timestamp ASC LIMIT 1'),
            {'s':'BTC/USDT','t':'5m','st':start})
        r2 = await session.execute(text('SELECT close FROM candles WHERE symbol=:s AND timeframe=:t AND timestamp<=:e ORDER BY timestamp DESC LIMIT 1'),
            {'s':'BTC/USDT','t':'5m','e':end})
        f,l = r1.fetchone(), r2.fetchone()
        ret=(float(l[0])-float(f[0]))/float(f[0])*100
        r3 = await session.execute(text('SELECT close FROM candles WHERE symbol=:s AND timeframe=:t AND timestamp>=:st AND timestamp<=:e ORDER BY timestamp ASC'),
            {'s':'BTC/USDT','t':'5m','st':start,'e':end})
        rows=r3.fetchall(); peak=float(rows[0][0]); mdd=0.0
        for i in range(0,len(rows),288):
            p=float(rows[i][0])
            if p>peak: peak=p
            dd=(p-peak)/peak*100
            if dd<mdd: mdd=dd
        print(f'{ret:.1f}|{mdd:.1f}')
    await engine.dispose()
asyncio.run(main())
" 2>/dev/null)

EMA_FULL=$(python -m ktb.cli trade-deep-dive --threshold -0.002 --start-date 2017-09-01 --end-date 2026-01-31 2>&1 | grep "5%")
THERMO_FULL=$(python -m ktb.cli trade-deep-dive --gate-type cycle --cycle-indicator thermocap_multiple --cycle-percentile 70 --start-date 2017-09-01 --end-date 2026-01-31 2>&1 | grep "5%")

BH_FRET=$(echo $BH_FULL | cut -d'|' -f1)
BH_FDD=$(echo $BH_FULL | cut -d'|' -f2)
EMA_FRET=$(echo "$EMA_FULL" | awk '{print $3}' | tr -d '%')
EMA_FDD=$(echo "$EMA_FULL" | awk '{print $4}' | tr -d '%')
EMA_FTR=$(echo "$EMA_FULL" | awk '{print $5}')
TH_FRET=$(echo "$THERMO_FULL" | awk '{print $3}' | tr -d '%')
TH_FDD=$(echo "$THERMO_FULL" | awk '{print $4}' | tr -d '%')
TH_FTR=$(echo "$THERMO_FULL" | awk '{print $5}')

printf "\n  %-6s  |  %+7s%%  %7s%%  %7s  |  %+7s%%  %7s%%  %7s  |  %+7s%%  %7s%%  %7s\n" \
    "TOTAL" "$BH_FRET" "$BH_FDD" "-" "$EMA_FRET" "$EMA_FDD" "$EMA_FTR" "$TH_FRET" "$TH_FDD" "$TH_FTR"
echo "============================================================================================================="
