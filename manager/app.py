"""Loopback-only synthetic Manager. Deliberately imports no hosted app config."""
import base64
import io
import secrets
from flask import Flask, jsonify, render_template, request, send_file, session
from manager.service import Manager, Conflict


def create_app(directory, analysis_adapter=None):
    app = Flask(__name__)
    service = Manager(directory, analysis_adapter=analysis_adapter)
    app.secret_key = service.secret
    app.config.update(MAX_CONTENT_LENGTH=25 * 1024 * 1024, SESSION_COOKIE_SAMESITE='Strict',
                      SESSION_COOKIE_HTTPONLY=True)
    app.extensions['manager'] = service
    fixtures = service.seed()

    @app.before_request
    def local_only():
        if request.host.split(':')[0] not in ('127.0.0.1', 'localhost') or request.remote_addr not in ('127.0.0.1', '::1'):
            return jsonify(error='Manager accepts loopback access only.'), 403
        if request.method != 'GET':
            if not session.get('csrf') or not secrets.compare_digest(session['csrf'], request.headers.get('X-Manager-CSRF', '')):
                return jsonify(error='Reload Manager before continuing.'), 403
            if request.headers.get('Origin') and request.headers['Origin'] != request.host_url.rstrip('/'):
                return jsonify(error='Cross-origin requests are disabled.'), 403
            if not request.is_json or not isinstance(request.get_json(silent=True), dict):
                return jsonify(error='Provide the required fields in a JSON object.'), 400

    @app.after_request
    def headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Content-Security-Policy'] = "default-src 'self'; img-src 'self' data:; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; connect-src 'self'"
        return response

    @app.errorhandler(KeyError)
    @app.errorhandler(TypeError)
    def malformed(error):
        return jsonify(error='Provide the required fields in a JSON object.'), 400

    @app.errorhandler(ValueError)
    def invalid(error):
        return jsonify(error=str(error)), 409 if isinstance(error, Conflict) else 400

    @app.get('/')
    def index():
        session.setdefault('csrf', secrets.token_hex(24))
        return render_template('manager.html', csrf=session['csrf'])

    @app.get('/static-maintenance.js')
    def maintenance_script():
        from pathlib import Path
        return send_file(Path(__file__).with_name('static-maintenance.js'), mimetype='text/javascript')

    @app.get('/api/state')
    def state():
        records = service.records()
        return jsonify(mode='synthetic', records=[{k: v for k, v in a.items() if k != 'content'} for a in records],
                       jobs=service.jobs(), health=service.health(), integrity=service.integrity(),
                       changes=service.change_history(), checks=service.check_history(), checkpoints=service.checkpoints(),
                       quarantine=service.quarantine_records(), settings=service.settings(),
                       due=service.due_status(), tasks=service.tasks(), duplicate_candidates=service.duplicate_candidates())

    @app.get('/api/demo-intake')
    def intake():
        from PIL import Image
        stream = io.BytesIO()
        Image.new('RGB', (240, 160), '#718399').save(stream, format='PNG')
        return jsonify(files=[fixtures[0], {'name': 'Saturday gathering.png',
                       'content': base64.b64encode(stream.getvalue()).decode()}])

    @app.post('/api/scan')
    def scan():
        return jsonify(service.scan(request.get_json()['files']))

    @app.post('/api/preview')
    def preview():
        data = request.get_json()
        return jsonify(service.preview(data['scan'], data['selected']))

    @app.post('/api/execute')
    def execute():
        data = request.get_json()
        if data.get('background') is True:
            job = service.execute(data['plan'], data['approval'], data.get('confirm'), start=False)
            if job['status'] in ('paused', 'queued'):
                start_worker(job['id'])
            return jsonify(service.job(job['id']))
        return jsonify(service.execute(data['plan'], data['approval'], data.get('confirm')))

    @app.post('/api/jobs/<job_id>/resume')
    def resume(job_id):
        if request.get_json(silent=True) and request.get_json().get('background') is True:
            start_worker(job_id)
            return jsonify(service.job(job_id))
        return jsonify(service.resume(job_id))

    def start_worker(job_id):
        import threading
        def run():
            try:
                service.resume(job_id)
            except Exception:
                app.logger.warning('Import worker stopped. Inspect the durable job outcome before resuming.')
        threading.Thread(target=run, name='manager-import', daemon=True).start()

    @app.post('/api/jobs/<job_id>/cancel')
    def cancel(job_id):
        return jsonify(service.cancel(job_id))

    @app.post('/api/analysis/preview')
    def analysis_preview():
        data = request.get_json()
        return jsonify(service.metadata_regeneration_preview(data['ids'],
            fields=data.get('fields', ['alt', 'tags']), missing_only=data.get('missing_only', True)))

    @app.get('/api/jobs/<job_id>')
    def job(job_id):
        return jsonify(service.job(job_id))

    @app.post('/api/review')
    def review():
        data = request.get_json()
        service.review(data['id'], data['version'], data['status'])
        return jsonify(saved=True)

    @app.get('/api/images/<image_id>')
    def image(image_id):
        image = next((r for r in service.assets() if r['id'] == image_id), None)
        if image is None:
            return '', 404
        from PIL import Image
        data = base64.b64decode(image['content'])
        with Image.open(io.BytesIO(data)) as original:
            mime = Image.MIME[original.format]
        return send_file(io.BytesIO(data), mimetype=mime)

    @app.get('/api/export')
    def export():
        return app.response_class(service.filtered_export(dict(request.args)), mimetype='text/csv',
                                  headers={'Content-Disposition': 'attachment; filename=catalog.csv'})

    @app.post('/api/maintenance/preview')
    def maintenance_preview():
        data = request.get_json()
        return jsonify(service.maintenance_preview(data['action'], data['ids'], data.get('options')))

    @app.post('/api/maintenance/execute')
    def maintenance_execute():
        data = request.get_json()
        return jsonify(service.maintenance_execute(data['plan'], data['approval'], data.get('confirm')))

    @app.post('/api/checks')
    def checks():
        return jsonify(service.run_checks())

    @app.post('/api/settings')
    def settings():
        data = request.get_json()
        return jsonify(service.save_settings(data['batch_size'], data['due_hours'], data.get('check_sets')))

    @app.get('/api/images/<image_id>/rendition/<name>')
    def rendition(image_id, name):
        metadata = service.meta(image_id)
        file = metadata.get('renditions', {}).get(name)
        if not file:
            return jsonify(error='This rendition is unavailable. Process the original first.'), 404
        raw = base64.b64decode(file['content'])
        return send_file(io.BytesIO(raw), mimetype='image/' + file['format'].lower(), as_attachment=True,
                         download_name=image_id + '-' + name)

    @app.post('/api/checkpoints')
    def checkpoint():
        return jsonify(id=service.snapshot(), coverage='Synthetic records and original bytes')

    @app.get('/api/checkpoints/<key>/rehearse')
    def recovery(key):
        result = service.restore_copy(key)
        return jsonify(records=len(result.pop('records')), **result)

    @app.get('/api/catalog')
    def catalog():
        return jsonify(records=[{k: v for k, v in a.items() if k != 'content'} for a in service.filtered_records(dict(request.args))])

    @app.get('/api/audit')
    def audit():
        return jsonify(entries=service.audit(dict(request.args)))

    @app.get('/api/audit/export')
    def audit_export():
        return app.response_class(service.audit_export(dict(request.args)), mimetype='text/csv',
                                  headers={'Content-Disposition': 'attachment; filename=activity.csv'})

    @app.post('/api/tasks/import')
    def import_task():
        return jsonify(service.import_task(request.get_json()))

    @app.post('/api/tasks/<task_id>/resolve')
    def finish_task(task_id):
        return jsonify(service.finish_task(task_id))

    return app
