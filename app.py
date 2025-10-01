from flask import Flask, jsonify, request, render_template
from flask_cors import CORS
from scheduled_analysis import ScheduledTradingAnalysis
from datetime import datetime
import logging
from config import SUPPORTED_INSTRUMENTS

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
CORS(app)

# Initialize analysis engine
analysis_engine = ScheduledTradingAnalysis()

@app.route('/')
def index():
    """Serve the main dashboard"""
    return render_template('index.html')

@app.route('/api/analysis')
def get_analysis():
    """Get analysis for all instruments or specific instrument"""
    instrument = request.args.get('instrument')
    
    try:
        if instrument:
            if instrument not in SUPPORTED_INSTRUMENTS:
                return jsonify({'error': 'Instrument not supported'}), 400
            
            analysis = analysis_engine.get_current_analysis(instrument)
            history = analysis_engine.get_analysis_history(instrument, hours=24)
            
            return jsonify({
                'status': 'success',
                'data': {
                    'current': analysis,
                    'history': history
                }
            })
        else:
            # Return all instruments
            all_analysis = analysis_engine.get_current_analysis()
            return jsonify({
                'status': 'success',
                'data': all_analysis,
                'timestamp': datetime.now().isoformat()
            })
            
    except Exception as e:
        logger.error(f"Error getting analysis: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/analysis/<instrument>')
def get_instrument_analysis(instrument):
    """Get analysis for specific instrument"""
    try:
        if instrument not in SUPPORTED_INSTRUMENTS:
            return jsonify({'error': 'Instrument not supported'}), 400
        
        analysis = analysis_engine.get_current_analysis(instrument)
        history = analysis_engine.get_analysis_history(instrument, hours=24)
        
        return jsonify({
            'status': 'success',
            'data': {
                'instrument': SUPPORTED_INSTRUMENTS[instrument],
                'current': analysis,
                'history': history
            }
        })
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/status')
def get_status():
    """Get system status"""
    try:
        status = analysis_engine.get_data_sources_status()
        return jsonify({
            'status': 'success',
            'data': {
                'sources_status': status,
                'last_update': datetime.now().isoformat(),
                'supported_instruments': list(SUPPORTED_INSTRUMENTS.keys())
            }
        })
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/refresh', methods=['POST'])
def refresh_data():
    """Manually trigger data refresh"""
    try:
        analysis_engine.perform_scheduled_analysis()
        return jsonify({'status': 'success', 'message': 'Data refresh triggered'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/instruments')
def get_instruments():
    """Get list of supported instruments"""
    return jsonify({
        'status': 'success',
        'data': SUPPORTED_INSTRUMENTS
    })

@app.route('/api/performance')
def get_performance():
    """Get trading performance report"""
    try:
        performance_report = analysis_engine.get_performance_report()
        return jsonify({
            'status': 'success',
            'data': performance_report
        })
    except Exception as e:
        logger.error(f"Error getting performance: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/backtest/<instrument>')
def run_backtest(instrument):
    """Run backtest for specific instrument"""
    try:
        days_back = request.args.get('days', 30, type=int)
        backtest_result = analysis_engine.run_backtest(instrument, days_back)
        return jsonify({
            'status': 'success',
            'data': backtest_result
        })
    except Exception as e:
        logger.error(f"Error running backtest: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/signals')
def get_signals():
    """Get historical signals"""
    try:
        instrument = request.args.get('instrument')
        days_back = request.args.get('days', 7, type=int)
        
        start_date = datetime.now() - timedelta(days=days_back)
        signals = analysis_engine.db.get_signals(
            instrument=instrument,
            start_date=start_date
        )
        
        return jsonify({
            'status': 'success',
            'data': signals
        })
    except Exception as e:
        logger.error(f"Error getting signals: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

if __name__ == '__main__':
    try:
        print("🚀 Starting Forex Analysis Platform...")
        print("📊 Supported Instruments: EUR/USD, DOWJONES, NASDAQ, US50")
        print("🌐 Dashboard available at: http://localhost:5000")
        app.run(debug=True, host='0.0.0.0', port=5000)
    except KeyboardInterrupt:
        print("\n🛑 Shutting down...")
        analysis_engine.stop()