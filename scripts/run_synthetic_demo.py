"""Seed and serve a disposable staff demo. Invoke only with TEST_MODE/local storage."""
import os
import sys
from io import BytesIO
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import Config


def main():
    if not (Config.TEST_MODE and Config.DEV_AUTH_BYPASS and Config.STORAGE_MODE == 'local'):
        raise RuntimeError('This demo requires explicit local test mode.')
    from PIL import Image, ImageDraw
    from src.local_client import LocalClient
    from src.image_processor import generate_web_derivatives
    from src.image_metadata import write_metadata
    from src.app import app
    app.jinja_env.auto_reload = True
    root = Path(Config.IMAGE_FOLDER)
    client = LocalClient()
    for number, name in enumerate(('Community dinner', 'Trail entrance', 'Neighborhood')):
        slug = name.lower().replace(' ', '-')
        filename = slug+'.webp'
        if client.record_exists(filename):
            continue
        image = Image.new('RGB', (2800 if number == 0 else 1200, 1800 if number == 0 else 800), '#C5D5D9')
        draw = ImageDraw.Draw(image)
        draw.polygon([(0, image.height), (image.width//2, image.height//3), image.size], fill='#71848C')
        draw.text((60, 60), name+' / synthetic sample', fill='black', font_size=48)
        data = BytesIO()
        image.save(data, format='PNG')
        original = data.getvalue()
        derived = generate_web_derivatives(original)
        metadata = {'slug': slug, 'qualityTier': 'hero-ready' if number == 0 else 'standard-only'}
        metadata['rights'] = {'approvedChannels': ['web'], 'expiration': 'perpetual',
                              'verification': {'status': 'verified', 'evidence': 'Generated local demonstration',
                                               'verifiedBy': 'synthetic-reviewer', 'verifiedOn': '2026-12-12'}}
        for key, area, variant in [('original', 'High-Res', dict(bytes=original, width=image.width, height=image.height, format='PNG', fileSize=len(original))),
                                   ('standard', 'WebP', derived['standard']), ('hero', 'Hero', derived['hero'])]:
            if not variant:
                continue
            relative = 'Community/'+slug+('.png' if key == 'original' else '.webp')
            path = root/area/relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(variant['bytes'])
            metadata[key] = {k: v for k, v in variant.items() if k != 'bytes'}
            metadata[key]['location'] = relative
        write_metadata(metadata, storage_mode='local', image_folder=str(root))
        client.create_record(filename, location='Community/'+filename, slug=slug,
                             alt_text='Synthetic sample of '+name.lower(), tags='Community, outdoors',
                             status='pending-review' if number == 2 else 'approved')
    app.run(host='0.0.0.0', port=8080, debug=False, use_reloader=False)


if __name__ == '__main__':
    main()
