# Property-group card images

Images on the property-group cards of the submit page ("Select properties"), one per group in
`frontend/components/submission.py` `PROPERTY_GROUPS`: `<group>.jpg`.

They are the images supplied in `design/`, resized to at most 720 px and saved as JPEG:

| Group | Source in design/ |
|---|---|
| structural | structural.jpg |
| electronic | electronic.png |
| magnetic | magnetic.png |
| optical | optical.jpg (cropped to 16:9 from y = 100 px, without its caption text) |
| vibrational | vibrational.webp |
| mechanical | mechanical.jpg |
| transport | transport.jpg |
| defects | defect.webp |
| other | e-beam.jpg |

To change one, replace the file here (any aspect ratio; the card crops it to 16:9).
