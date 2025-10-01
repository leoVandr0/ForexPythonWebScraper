import json
import os
from datetime import datetime, timedelta
from data_acquisation import EnhancedDataAcquisition
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
import logging
from typing import List, Tuple
from config import SUPPORTED_INSTRUMENTS, ANALYSIS_CONFIG, EMAIL_CONFIG
from database import TradingDatabase

# Setup logging
logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)

class ScheduledTradingAnalysis:
    def __init__(self, update_interval_minutes: int = None):
        self.data_acquisition = EnhancedDataAcquisition()
        self.update_interval = update_interval_minutes or ANALYSIS_CONFIG['update_interval_minutes']
        self.scheduler = BackgroundScheduler()
        self.db = TradingDatabase()
        
        # Analysis storage
        self.latest_analysis = {}
        self.analysis_history = {}
        
        # Initialize for all instruments
        for instrument in SUPPORTED_INSTRUMENTS.keys():
            self.analysis_history[instrument] = []
        
        self.setup_scheduler()
    
    def setup_scheduler(self):
        """Setup periodic analysis"""
        trigger = IntervalTrigger(minutes=self.update_interval)
        self.scheduler.add_job(
            self.perform_scheduled_analysis,
            trigger=trigger,
            id='trading_analysis',
            next_run_time=datetime.now()
        )
        # Schedule weekday morning report at 04:00 Africa/Johannesburg
        try:
            self.scheduler.add_job(
                self.send_morning_report,
                trigger=CronTrigger(day_of_week='mon-fri', hour=4, minute=0, timezone='Africa/Johannesburg'),
                id='morning_market_report'
            )
            logger.info("Morning report job scheduled for 04:00 CAT, Mon-Fri")
        except Exception as e:
            logger.error(f"Failed to schedule morning report: {e}")

        self.scheduler.start()
        logger.info(f"Scheduled analysis started. Updates every {self.update_interval} minutes.")
    
    def perform_scheduled_analysis(self):
        """Perform analysis for all instruments"""
        try:
            logger.info("🔄 Performing scheduled analysis...")
            
            for instrument in SUPPORTED_INSTRUMENTS.keys():
                analysis = self.analyze_instrument(instrument)
                self.latest_analysis[instrument] = analysis
                self.analysis_history[instrument].append(analysis)
                
                # Keep history manageable
                if len(self.analysis_history[instrument]) > 100:
                    self.analysis_history[instrument] = self.analysis_history[instrument][-100:]
            
            logger.info("✅ Analysis completed for all instruments")
            
        except Exception as e:
            logger.error(f"❌ Scheduled analysis failed: {e}")
    
    def analyze_instrument(self, instrument: str) -> dict:
        """Analyze specific instrument"""
        instrument_type = SUPPORTED_INSTRUMENTS[instrument]['type']
        
        if instrument_type == 'forex':
            return self.analyze_forex_pair(instrument)
        else:
            return self.analyze_index(instrument)
    
    def analyze_forex_pair(self, pair: str) -> dict:
        """Analyze EUR/USD specifically"""
        logger.info(f"🔍 Analyzing {pair}...")
        
        # Get data
        economic_events = self.data_acquisition.scrape_forex_factory_calendar()
        sentiment_data = self.data_acquisition.scrape_myfxbook_sentiment('EURUSD')
        market_news = self.data_acquisition.scrape_market_news()
        
        # Analysis logic
        score = 0
        max_score = 4
        reasons = []
        
        # 1. Economic Events Analysis
        event_score, event_reasons = self.analyze_forex_events(economic_events)
        score += event_score
        reasons.extend(event_reasons)
        
        # 2. Sentiment Analysis (Contrarian)
        sentiment_score, sentiment_reason = self.analyze_forex_sentiment(sentiment_data)
        score += sentiment_score
        reasons.append(sentiment_reason)
        
        # 3. News Sentiment
        news_score, news_reason = self.analyze_news_sentiment(market_news, 'EUR/USD')
        score += news_score
        reasons.append(news_reason)
        
        # 4. Technical Bias (Simplified)
        tech_score, tech_reason = self.get_technical_bias(pair)
        score += tech_score
        reasons.append(tech_reason)
        
        bias, confidence = self.determine_bias(score, max_score)
        
        summary = self.build_forex_summary(pair, economic_events, sentiment_data, market_news, bias, confidence)
        recommendation = self.make_trade_recommendation(
            bias=bias,
            confidence=confidence,
            instrument_type='forex',
            context={
                'sentiment_long_pct': sentiment_data.get('long_percentage', 50),
                'events_count': len(economic_events),
                'positive_news': len([n for n in market_news if n.get('sentiment') == 'positive']),
                'negative_news': len([n for n in market_news if n.get('sentiment') == 'negative'])
            }
        )
        
        analysis_result = {
            'instrument': pair,
            'type': 'forex',
            'bias': bias,
            'confidence': confidence,
            'score': score,
            'max_score': max_score,
            'reasons': reasons,
            'timestamp': datetime.now().isoformat(),
            'data_quality': self.assess_data_quality(sentiment_data, market_news),
            'summary': summary,
            'recommendation': recommendation
        }
        
        # Store signal in database
        signal_id = self.db.store_bias_signal(
            instrument=pair,
            timeframe='5min',
            signal_date=datetime.now(),
            bias=bias,
            confidence=confidence,
            score=score,
            max_score=max_score,
            reasons=reasons,
            summary=summary,
            recommendation=recommendation,
            data_quality=analysis_result['data_quality']
        )
        
        # Create trade if recommendation is BUY/SELL
        if recommendation.get('action') in ['BUY', 'SELL'] and signal_id:
            self._create_trade_from_signal(signal_id, pair, recommendation)
        
        return analysis_result
    
    def analyze_index(self, index: str) -> dict:
        """Analyze stock indices"""
        logger.info(f"🔍 Analyzing {index}...")
        
        index_data = self.data_acquisition.scrape_index_data(index)
        market_news = self.data_acquisition.scrape_market_news()
        
        score = 0
        max_score = 3
        reasons = []
        
        # 1. Price Action Analysis
        price_score, price_reason = self.analyze_index_price(index_data)
        score += price_score
        reasons.append(price_reason)
        
        # 2. Market News Sentiment
        news_score, news_reason = self.analyze_news_sentiment(market_news, index)
        score += news_score
        reasons.append(news_reason)
        
        # 3. Market Hours Analysis
        hours_score, hours_reason = self.analyze_market_hours(index)
        score += hours_score
        reasons.append(hours_reason)
        
        bias, confidence = self.determine_bias(score, max_score)
        
        summary = self.build_index_summary(index, index_data, market_news, bias, confidence)
        recommendation = self.make_trade_recommendation(
            bias=bias,
            confidence=confidence,
            instrument_type='index',
            context={
                'price': index_data.get('price', 0),
                'change': index_data.get('change', 0),
                'change_percent': index_data.get('change_percent', 0),
                'positive_news': len([n for n in market_news if n.get('sentiment') == 'positive']),
                'negative_news': len([n for n in market_news if n.get('sentiment') == 'negative'])
            }
        )
        
        analysis_result = {
            'instrument': index,
            'type': 'index',
            'bias': bias,
            'confidence': confidence,
            'score': score,
            'max_score': max_score,
            'reasons': reasons,
            'current_price': index_data.get('price', 0),
            'change': index_data.get('change', 0),
            'timestamp': datetime.now().isoformat(),
            'summary': summary,
            'recommendation': recommendation
        }
        
        # Get current price for entry
        current_price = index_data.get('price', 0)
        
        # Store signal in database
        signal_id = self.db.store_bias_signal(
            instrument=index,
            timeframe='5min',
            signal_date=datetime.now(),
            bias=bias,
            confidence=confidence,
            score=score,
            max_score=max_score,
            reasons=reasons,
            summary=summary,
            recommendation=recommendation,
            data_quality='good',  # Index data is generally reliable
            entry_price=current_price
        )
        
        # Create trade if recommendation is BUY/SELL
        if recommendation.get('action') in ['BUY', 'SELL'] and signal_id and current_price:
            self._create_trade_from_signal(signal_id, index, recommendation, current_price)
        
        return analysis_result

    def build_forex_summary(self, pair: str, events, sentiment_data: dict, news: list, bias: str, confidence: str) -> str:
        usd_events = [e for e in events if e.get('currency') == 'USD']
        eur_events = [e for e in events if e.get('currency') == 'EUR']
        positive_news = len([n for n in news if n.get('sentiment') == 'positive'])
        negative_news = len([n for n in news if n.get('sentiment') == 'negative'])
        long_pct = sentiment_data.get('long_percentage', 50)
        points = []
        points.append(f"Bias: {bias} (confidence: {confidence})")
        if usd_events:
            points.append(f"USD events: {len(usd_events)} today; {len([e for e in usd_events if e.get('impact') == 'High'])} high-impact")
        if eur_events:
            points.append(f"EUR events: {len(eur_events)} today; {len([e for e in eur_events if e.get('impact') == 'High'])} high-impact")
        points.append(f"Retail sentiment long: {long_pct}%")
        points.append(f"News sentiment: {positive_news} positive, {negative_news} negative")
        return "; ".join(points)

    def build_index_summary(self, index: str, index_data: dict, news: list, bias: str, confidence: str) -> str:
        positive_news = len([n for n in news if n.get('sentiment') == 'positive'])
        negative_news = len([n for n in news if n.get('sentiment') == 'negative'])
        change_pct = index_data.get('change_percent', 0)
        points = []
        points.append(f"Bias: {bias} (confidence: {confidence})")
        points.append(f"Change: {change_pct:.2f}% today")
        points.append(f"News sentiment: {positive_news} positive, {negative_news} negative")
        return "; ".join(points)

    def make_trade_recommendation(self, bias: str, confidence: str, instrument_type: str, context: dict) -> dict:
        action_map = {
            'BULLISH': 'BUY',
            'MILDLY BULLISH': 'BUY',
            'NEUTRAL': 'HOLD',
            'MILDLY BEARISH': 'SELL',
            'BEARISH': 'SELL'
        }
        action = action_map.get(bias, 'HOLD')
        risk_level = 'high' if confidence == 'low' else ('medium' if confidence == 'medium' else 'low')
        rationale_parts = [f"Bias suggests {action}"]
        if instrument_type == 'forex' and 'sentiment_long_pct' in context:
            rationale_parts.append(f"retail long {context['sentiment_long_pct']}% (contrarian)")
        if 'change_percent' in context and context.get('change_percent'):
            cp = context['change_percent']
            rationale_parts.append(f"price change {cp:.2f}%")
        if 'positive_news' in context and 'negative_news' in context:
            rationale_parts.append(f"news {context['positive_news']}+/ {context['negative_news']}-")
        rationale = ", ".join(rationale_parts)
        hints = {}
        if instrument_type == 'index' and 'price' in context:
            price = context.get('price', 0)
            if price:
                if action == 'BUY':
                    hints['entry_hint'] = f"Buy on minor dips near {round(price * 0.998, 2)}"
                    hints['stop_loss_hint'] = f"SL below {round(price * 0.99, 2)}"
                    hints['take_profit_hint'] = f"TP near {round(price * 1.01, 2)}"
                elif action == 'SELL':
                    hints['entry_hint'] = f"Sell on minor rallies near {round(price * 1.002, 2)}"
                    hints['stop_loss_hint'] = f"SL above {round(price * 1.01, 2)}"
                    hints['take_profit_hint'] = f"TP near {round(price * 0.99, 2)}"
        return {
            'action': action,
            'rationale': rationale,
            'risk_level': risk_level,
            **hints
        }
    
    def analyze_forex_events(self, events: List[dict]) -> Tuple[int, List[str]]:
        score = 0
        reasons = []
        
        usd_events = [e for e in events if e.get('currency') == 'USD']
        eur_events = [e for e in events if e.get('currency') == 'EUR']
        
        # Positive for EUR/USD if: USD negative events OR EUR positive events
        negative_usd = len([e for e in usd_events if e.get('impact') == 'High'])
        positive_eur = len([e for e in eur_events if e.get('impact') == 'High'])
        
        if negative_usd > 0:
            score += 1
            reasons.append(f"📅 {negative_usd} high-impact USD events today")
        if positive_eur > 0:
            score += 1
            reasons.append(f"📅 {positive_eur} high-impact EUR events today")
        
        return score, reasons
    
    def analyze_forex_sentiment(self, sentiment_data: dict) -> Tuple[int, str]:
        long_pct = sentiment_data.get('long_percentage', 50)
        
        # Contrarian logic: if most are short, be bullish
        if long_pct < 30:
            return 1, f"📊 Contrarian bullish: {long_pct}% long (most traders short)"
        elif long_pct > 70:
            return -1, f"📊 Contrarian bearish: {long_pct}% long (most traders long)"
        else:
            return 0, f"📊 Neutral sentiment: {long_pct}% long"
    
    def analyze_index_price(self, index_data: dict) -> Tuple[int, str]:
        change = index_data.get('change', 0)
        change_pct = index_data.get('change_percent', 0)
        
        if change > 0:
            if change_pct > 1.0:
                return 1, f"📈 Strong bullish momentum: +{change_pct:.2f}%"
            else:
                return 0.5, f"📈 Mildly bullish: +{change_pct:.2f}%"
        else:
            if change_pct < -1.0:
                return -1, f"📉 Strong bearish momentum: {change_pct:.2f}%"
            else:
                return -0.5, f"📉 Mildly bearish: {change_pct:.2f}%"
    
    def analyze_news_sentiment(self, news: List[dict], instrument: str) -> Tuple[int, str]:
        if not news:
            return 0, "📰 No recent news data"
        
        positive = len([n for n in news if n.get('sentiment') == 'positive'])
        negative = len([n for n in news if n.get('sentiment') == 'negative'])
        total = len(news)
        
        sentiment_ratio = (positive - negative) / total if total > 0 else 0
        
        if sentiment_ratio > 0.3:
            return 1, f"📰 Positive news sentiment ({positive}/{total} positive)"
        elif sentiment_ratio < -0.3:
            return -1, f"📰 Negative news sentiment ({negative}/{total} negative)"
        else:
            return 0, f"📰 Mixed news sentiment ({positive} positive, {negative} negative)"
    
    def analyze_market_hours(self, index: str) -> Tuple[int, str]:
        now = datetime.now().time()
        market_open = datetime.strptime("14:30", "%H:%M").time()  # 9:30 AM EST
        market_close = datetime.strptime("21:00", "%H:%M").time()  # 4:00 PM EST
        
        if market_open <= now <= market_close:
            return 0.5, "🕒 During trading hours - higher confidence"
        else:
            return 0, "🕒 Outside trading hours - lower liquidity"
    
    def get_technical_bias(self, pair: str) -> Tuple[int, str]:
        # Simplified technical analysis - in real implementation, integrate with tradingview or similar
        # For now, using a neutral bias
        return 0, "📊 Technical analysis: Neutral (implement advanced TA)"
    
    def determine_bias(self, score: float, max_score: int) -> Tuple[str, str]:
        ratio = score / max_score
        
        if ratio >= 0.5:
            return "BULLISH", "high"
        elif ratio >= 0.2:
            return "MILDLY BULLISH", "medium"
        elif ratio >= -0.2:
            return "NEUTRAL", "low"
        elif ratio >= -0.5:
            return "MILDLY BEARISH", "medium"
        else:
            return "BEARISH", "high"
    
    def assess_data_quality(self, sentiment_data: dict, news_data: List[dict]) -> str:
        if sentiment_data.get('is_default', False) or not news_data:
            return "limited"
        elif len(news_data) < 5:
            return "moderate"
        else:
            return "good"
    
    def get_current_analysis(self, instrument: str = None):
        if instrument:
            return self.latest_analysis.get(instrument)
        return self.latest_analysis
    
    def get_analysis_history(self, instrument: str, hours: int = 24):
        if instrument not in self.analysis_history:
            return []
        
        cutoff = datetime.now() - timedelta(hours=hours)
        return [a for a in self.analysis_history[instrument] 
                if datetime.fromisoformat(a['timestamp']) > cutoff]
    
    def get_data_sources_status(self):
        status = {}
        for source, config in SUPPORTED_INSTRUMENTS.items():
            status[source] = {
                'last_analysis': self.latest_analysis.get(source, {}).get('timestamp'),
                'data_quality': self.latest_analysis.get(source, {}).get('data_quality', 'unknown')
            }
        return status
    
    # -------------------- Email Morning Report --------------------
    def send_morning_report(self):
        try:
            if not EMAIL_CONFIG.get('smtp_host') or not EMAIL_CONFIG.get('to_addresses'):
                logger.warning("Email not sent: EMAIL_CONFIG missing host or recipients")
                return

            # Ensure analysis is current before composing report
            self.perform_scheduled_analysis()

            subject = f"Morning Market Report - {datetime.now().strftime('%Y-%m-%d')}"
            html_body = self.build_morning_report_html()
            self._send_email(subject=subject, html=html_body)
            logger.info("Morning market report email sent")
        except Exception as e:
            logger.error(f"Failed to send morning report: {e}")

    def build_morning_report_html(self) -> str:
        now_str = datetime.now().strftime('%A, %d %B %Y %H:%M')
        sections = []
        sections.append(f"<h2 style=\"margin:0 0 8px\">Morning Market Report</h2><div style=\"color:#555\">{now_str} (Africa/Johannesburg)</div>")
        
        # Educational content
        sections.append("""
        <div style="margin: 20px 0; padding: 15px; background: #f8f9fa; border-left: 4px solid #007bff;">
            <h3 style="margin-top: 0;">📚 Markets on the Brink: Identifying Forex, Indices, and Commodities Ready for a Breakout</h3>
            <p>Identifying when a financial market is poised for a significant move is the cornerstone of successful trading. For forex, indices, and commodities, this readiness for movement hinges on a confluence of fundamental drivers and technical signals. By understanding and interpreting these signs, traders can better position themselves for potential opportunities.</p>
            
            <h4>Key Signals Across All Markets</h4>
            <p>Before diving into specifics for each asset class, it's important to recognize two overarching types of analysis that traders use to gauge market sentiment and predict movement:</p>
            <ul>
                <li><strong>Fundamental Analysis:</strong> This involves examining economic data, news events, and geopolitical factors to determine an asset's intrinsic value and potential future direction.</li>
                <li><strong>Technical Analysis:</strong> This focuses on chart patterns, trading volumes, and statistical indicators to identify trends and predict future price movements based on historical data.</li>
            </ul>
            <p>A market that is "ready to move" often exhibits a build-up of pressure, either from underlying economic forces or from a period of consolidation in its price action. The most powerful signals often come from the alignment of both fundamental and technical indicators.</p>
            
            <h4>📈 Forex: Reading the Global Economic Pulse</h4>
            <p>The foreign exchange market is driven by the relative strength of different economies. A currency pair is ready to move when there's a significant divergence in the economic outlook of the two corresponding countries.</p>
            
            <h5>Fundamental Signs to Watch:</h5>
            <ul>
                <li><strong>Interest Rate Decisions:</strong> Central bank announcements on interest rates are a primary driver of currency value.</li>
                <li><strong>Key Economic Data Releases:</strong> Look for major deviations from consensus forecasts in inflation data (CPI, PPI), employment data, GDP, and retail sales.</li>
                <li><strong>Geopolitical Events:</strong> Political instability, elections, and major policy changes can significantly impact currency values.</li>
            </ul>
            
            <h4>📊 Indices: Gauging the Health of the Stock Market</h4>
            <p>Stock market indices represent a basket of top companies and are a barometer of overall economic health. An index is poised to move when there are shifts in broader economic sentiment or corporate profitability expectations.</p>
            
            <h5>Fundamental Signs to Watch:</h5>
            <ul>
                <li><strong>Leading Economic Indicators:</strong> PMI readings above 50, consumer confidence, and building permits.</li>
                <li><strong>Corporate Earnings Season:</strong> Quarterly earnings reports can significantly influence index direction.</li>
                <li><strong>Central Bank Policy:</strong> Monetary policy changes from central banks have major impact on indices.</li>
            </ul>
            
            <h4>⛏️ Commodities: The Dynamics of Supply and Demand</h4>
            <p>Commodity prices are primarily driven by supply and demand fundamentals. A commodity is ready for a significant move when there is a real or anticipated imbalance between supply and demand.</p>
            
            <h5>Fundamental Signs to Watch:</h5>
            <ul>
                <li><strong>Supply and Demand Reports:</strong> Official reports from organizations like EIA for oil or USDA for agricultural commodities.</li>
                <li><strong>Weather Patterns:</strong> For agricultural commodities, weather is crucial for supply.</li>
                <li><strong>Global Economic Growth:</strong> Demand for industrial commodities is tied to global economic health.</li>
            </ul>
        </div>
        """)

        # Overview
        sections.append("<h3>Overview</h3>")
        overview_points = []
        for instrument, analysis in self.latest_analysis.items():
            if not analysis:
                continue
            overview_points.append(
                f"<li><strong>{instrument}</strong>: {analysis.get('bias','?')} (confidence: {analysis.get('confidence','?')}) - score {analysis.get('score',0)}/{analysis.get('max_score',0)}</li>"
            )
        sections.append(f"<ul>{''.join(overview_points)}</ul>")

        # Detailed per instrument
        for instrument, analysis in self.latest_analysis.items():
            if not analysis:
                continue
            sections.append(f"<h3 style=\"margin-top:16px\">{instrument}</h3>")
            if analysis.get('summary'):
                sections.append(f"<p>{analysis['summary']}</p>")
            if analysis.get('reasons'):
                sections.append("<ul>" + ''.join([f"<li>{r}</li>" for r in analysis['reasons']]) + "</ul>")
            rec = analysis.get('recommendation', {})
            if rec:
                sections.append("<div style=\"padding:10px; background:#f6f9fc; border-radius:8px;\">")
                sections.append(f"<strong>Recommendation:</strong> {rec.get('action','HOLD')}<br/>")
                if rec.get('rationale'):
                    sections.append(f"<span style=\"color:#444\">Reason: {rec['rationale']}</span><br/>")
                if rec.get('risk_level'):
                    sections.append(f"Risk: {rec['risk_level']}<br/>")
                if rec.get('entry_hint'):
                    sections.append(f"Entry hint: {rec['entry_hint']}<br/>")
                if rec.get('stop_loss_hint'):
                    sections.append(f"SL hint: {rec['stop_loss_hint']}<br/>")
                if rec.get('take_profit_hint'):
                    sections.append(f"TP hint: {rec['take_profit_hint']}<br/>")
                sections.append("</div>")

        # Historical context (last 24h snapshot)
        sections.append("<h3 style=\"margin-top:16px\">Historical Context (24h)</h3>")
        sections.append("<p>Recent bias and confidence from the last 24 hours:</p>")
        for instrument in SUPPORTED_INSTRUMENTS.keys():
            history = self.get_analysis_history(instrument, hours=24)
            if not history:
                continue
            items = ''.join([
                f"<li>{h['timestamp'].split('T')[1][:5]} — {h['bias']} ({h['confidence']}) score {h['score']}/{h['max_score']}</li>"
                for h in history[-10:]
            ])
            sections.append(f"<strong>{instrument}</strong><ul>{items}</ul>")

        html = f"""
        <div style=\"font-family:Segoe UI, Arial, Helvetica, sans-serif; color:#1f2937;\">
            {''.join(sections)}
            <hr style=\"margin:16px 0; border:none; border-top:1px solid #e5e7eb\"/>
            <div style=\"font-size:12px; color:#6b7280\">Automated report. Times are Africa/Johannesburg.</div>
        </div>
        """
        return html

    def _send_email(self, subject: str, html: str):
        import smtplib
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText

        msg = MIMEMultipart('alternative')
        msg['Subject'] = subject
        msg['From'] = EMAIL_CONFIG['from_address']
        msg['To'] = ', '.join(EMAIL_CONFIG['to_addresses'])
        msg.attach(MIMEText(html, 'html'))

        if EMAIL_CONFIG.get('use_tls', True):
            server = smtplib.SMTP(EMAIL_CONFIG['smtp_host'], EMAIL_CONFIG['smtp_port'])
            server.starttls()
        else:
            server = smtplib.SMTP_SSL(EMAIL_CONFIG['smtp_host'], EMAIL_CONFIG['smtp_port'])

        if EMAIL_CONFIG.get('smtp_username'):
            server.login(EMAIL_CONFIG['smtp_username'], EMAIL_CONFIG['smtp_password'])
        server.sendmail(EMAIL_CONFIG['from_address'], EMAIL_CONFIG['to_addresses'], msg.as_string())
        server.quit()

    # -------------------- Trade Management and Backtesting --------------------
    def _create_trade_from_signal(self, signal_id: int, instrument: str, recommendation: dict, entry_price: float):
        """Create a trade entry from a signal with proper trade parameters"""
        try:
            action = recommendation.get('action')
            confidence = recommendation.get('risk_level', 'medium')
            
            # Determine trade type
            trade_type = 'LONG' if action == 'BUY' else 'SHORT'
            
            # Calculate target and stop loss based on confidence and instrument
            target_price, stop_loss_price = self._calculate_trade_levels(
                instrument, trade_type, entry_price, confidence
            )
            
            # Calculate reward/risk ratio
            if trade_type == 'LONG':
                reward = abs(target_price - entry_price)
                risk = abs(entry_price - stop_loss_price)
            else:  # SHORT
                reward = abs(entry_price - target_price)
                risk = abs(stop_loss_price - entry_price)
            
            reward_risk_ratio = reward / risk if risk > 0 else 2.0
            
            # Create trade
            trade_id = self.db.create_trade(
                signal_id=signal_id,
                instrument=instrument,
                trade_type=trade_type,
                entry_price=entry_price,
                entry_date=datetime.now(),
                target_price=target_price,
                stop_loss_price=stop_loss_price,
                reward_risk_ratio=reward_risk_ratio
            )
            
            logger.info(f"Created {trade_type} trade {trade_id} for {instrument} at {entry_price}")
            logger.info(f"Target: {target_price}, Stop Loss: {stop_loss_price}, R:R = {reward_risk_ratio:.2f}")
            
        except Exception as e:
            logger.error(f"Error creating trade: {e}")
    
    def _calculate_trade_levels(self, instrument: str, trade_type: str, entry_price: float, confidence: str) -> Tuple[float, float]:
        """Calculate target and stop loss levels based on instrument and confidence"""
        # Define risk percentages based on confidence
        risk_percentages = {
            'high': 0.5,    # 0.5% risk
            'medium': 1.0,  # 1.0% risk
            'low': 1.5     # 1.5% risk
        }
        
        risk_pct = risk_percentages.get(confidence, 1.0)
        reward_pct = risk_pct * 2.0  # 2:1 reward/risk ratio
        
        if trade_type == 'LONG':
            target_price = entry_price * (1 + reward_pct / 100)
            stop_loss_price = entry_price * (1 - risk_pct / 100)
        else:  # SHORT
            target_price = entry_price * (1 - reward_pct / 100)
            stop_loss_price = entry_price * (1 + risk_pct / 100)
        
        return target_price, stop_loss_price
    
    def _get_current_price(self, instrument: str) -> float:
        """Get current price for an instrument (simplified implementation)"""
        # In real implementation, this would fetch live prices
        # For now, return a mock price based on instrument type
        mock_prices = {
            'EUR/USD': 1.0850,
            'DOWJONES': 35000,
            'NASDAQ': 15000,
            'US50': 4500
        }
        return mock_prices.get(instrument, 1000)
    
    def close_expired_trades(self, hours_to_close: int = 24):
        """Close trades that have been open for too long"""
        try:
            open_trades = self.db.get_open_trades()
            cutoff_time = datetime.now() - timedelta(hours=hours_to_close)
            
            for trade in open_trades:
                if datetime.fromisoformat(trade['entry_date']) < cutoff_time:
                    # Get current price and close trade
                    current_price = self._get_current_price(trade['instrument'])
                    if current_price:
                        self.db.close_trade(
                            trade_id=trade['id'],
                            exit_price=current_price,
                            exit_date=datetime.now()
                        )
                        logger.info(f"Closed expired trade {trade['id']}")
        except Exception as e:
            logger.error(f"Error closing expired trades: {e}")
    
    def get_performance_report(self) -> dict:
        """Get comprehensive performance report"""
        try:
            performance = self.db.get_trade_performance()
            open_trades = self.db.get_open_trades()
            
            # Get recent signals
            recent_signals = self.db.get_signals(
                start_date=datetime.now() - timedelta(days=7)
            )
            
            return {
                'performance': performance,
                'open_trades_count': len(open_trades),
                'recent_signals_count': len(recent_signals),
                'open_trades': open_trades,
                'recent_signals': recent_signals[-10:]  # Last 10 signals
            }
        except Exception as e:
            logger.error(f"Error getting performance report: {e}")
            return {}
    
    def run_backtest(self, instrument: str, days_back: int = 30) -> dict:
        """Run backtest on historical signals (simplified version)"""
        try:
            start_date = datetime.now() - timedelta(days=days_back)
            signals = self.db.get_signals(
                instrument=instrument,
                start_date=start_date
            )
            
            if not signals:
                return {'error': 'No signals found for backtesting'}
            
            # Simulate trades
            total_pnl = 0
            correct_trades = 0
            total_trades = 0
            
            for signal in signals:
                if signal['recommendation'].get('action') in ['BUY', 'SELL']:
                    # Simulate trade outcome (simplified)
                    # In real implementation, use actual price data
                    simulated_pnl = self._simulate_trade_outcome(signal)
                    total_pnl += simulated_pnl
                    total_trades += 1
                    
                    if simulated_pnl > 0:
                        correct_trades += 1
            
            win_rate = (correct_trades / total_trades * 100) if total_trades > 0 else 0
            
            return {
                'instrument': instrument,
                'period_days': days_back,
                'total_signals': len(signals),
                'total_trades': total_trades,
                'correct_trades': correct_trades,
                'win_rate': win_rate,
                'total_pnl': total_pnl,
                'avg_pnl': total_pnl / total_trades if total_trades > 0 else 0
            }
        except Exception as e:
            logger.error(f"Error running backtest: {e}")
            return {'error': str(e)}
    
    def _simulate_trade_outcome(self, signal: dict) -> float:
        """Simulate trade outcome (simplified)"""
        # This is a simplified simulation
        # In real implementation, use actual price data and proper entry/exit logic
        bias = signal['bias']
        confidence = signal['confidence']
        
        # Simulate P&L based on bias strength and confidence
        if 'BULLISH' in bias:
            base_pnl = 0.5 if confidence == 'high' else 0.3
        elif 'BEARISH' in bias:
            base_pnl = -0.5 if confidence == 'high' else -0.3
        else:
            base_pnl = 0
        
        # Add some randomness to simulate market volatility
        import random
        random_factor = random.uniform(-0.2, 0.2)
        return base_pnl + random_factor

    def stop(self):
        self.scheduler.shutdown()
