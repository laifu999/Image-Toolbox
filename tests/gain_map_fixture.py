from PIL import Image


APPLE_GAIN_MAP_XMP = b'''<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description xmlns:apple="http://ns.apple.com/HDRGainMap/1.0/"
                   xmlns:aux="http://ns.apple.com/pixeldatainfo/1.0/">
    <apple:HDRGainMapVersion>131072</apple:HDRGainMapVersion>
    <aux:AuxiliaryImageType>urn:com:apple:photo:2020:aux:hdrgainmap</aux:AuxiliaryImageType>
  </rdf:Description>
</rdf:RDF>'''


def write_gain_map_jpeg(path, *, auxiliary_xmp=APPLE_GAIN_MAP_XMP, base_xmp=None, icc_profile=None):
    base_exif = Image.Exif()
    base_exif[271] = "Primary fixture"
    base_exif[274] = 6
    auxiliary_exif = Image.Exif()
    auxiliary_exif[271] = "Auxiliary fixture"
    auxiliary_exif[274] = 3
    with Image.new("RGB", (64, 48), "red") as base, Image.new("L", (32, 24), 128) as auxiliary:
        base.paste("blue", (0, 0, 32, 24))
        auxiliary.encoderinfo = {"xmp": auxiliary_xmp, "exif": auxiliary_exif}
        base.save(path, "MPO", save_all=True, append_images=[auxiliary], xmp=base_xmp,
                  exif=base_exif, icc_profile=icc_profile)
    return path
