"""Firebase service-account key for real-time push (built into the code on purpose, so no environment setting is needed).

KEEP THIS FILE PRIVATE. Anyone who has it can send notifications to every GenzVPN user. Do not publish it, do not put it
in the Android app, and do not commit it to a public repository. If it ever leaks: Firebase console > Project settings >
Service accounts > Manage service account permissions > Keys > delete this key, create a new one, and paste it here.
"""
INFO = { 'auth_provider_x509_cert_url': 'https://www.googleapis.com/oauth2/v1/certs',
  'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
  'client_email': 'firebase-adminsdk-fbsvc@genzvpn.iam.gserviceaccount.com',
  'client_id': '104352688122606623987',
  'client_x509_cert_url': 'https://www.googleapis.com/robot/v1/metadata/x509/firebase-adminsdk-fbsvc%40genzvpn.iam.gserviceaccount.com',
  'private_key': '-----BEGIN PRIVATE KEY-----\n'
                 'MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC09LIkL6+l3Weq\n'
                 'YQOOBerHq00sxfGkeacD2IAw3vnTDPd1RGYm+mKr7MypkFGrpfKSuJy1twQagkMJ\n'
                 'W1yq2d48qlj5ybwmumPbI37ezImgZLKPomllYr2bB3qbxOhuD+2IJ0eJibaW2gkn\n'
                 'MT4bwfVJ4DDCodxxhS5rmUwiP+j5h6Tv8ogMVBQ+ytCjj9tL7AnaLyOniwEA+diG\n'
                 'nXx3CSpeLJ2yCCQrnKpdCpkzRGQIUIACOlEzlIP3LAb17nw930Hywej45WLWDOJd\n'
                 'MFLsd3FbNc4o9B3H/9WyZgzzvRc6E4Ru14L9Lo3sMW70SCTD2YNawBh0iqSVEzSD\n'
                 'qtRnu3YbAgMBAAECggEAH1806zUhPJ5P9KfxF9RKyecW8CY5KIy2ueH1B4QAx+g9\n'
                 'lqUPGL7cEHZzXQpaPmn8zhcXhCGAop/mw16FiFFRSC84UcX5yrURztIukq3fRmFu\n'
                 '25wKrbsaqB/5z7upmDtGsQ4uRtgLQcf3QkY1QFa2EeK+UWACeePfEmR3YJC38VqZ\n'
                 '5Coy/4eAf5Vc2lK/ilpVE5GWV4Aj6NbAxUbkPYBQn/ePzw9OkkRwsQUtgP/Lm25n\n'
                 '0TSBl7q+RD1PfxyTvjyY/NFLua7ZDeg8BPWBieC6JSQDoc5LYrfW38OpJY6nVGvS\n'
                 'Uplf/qNPLfPHTK3LDjsgNeGaEnbs/2m966fdhOTaIQKBgQDutCRFuQyrThLJhpt5\n'
                 'JLcPjTO3MKn08RmAOrKtQH9MwfReeMqnadHbFoSCLdUCsCqiULd1r5LvP0ZiWuus\n'
                 'W3zdP502Lv/2KgizM4kDpXtk5CnB4VBv9VKcUCwrPhZbKGdrjboHXcCtVFRtO/Hn\n'
                 'JlVvXsyKln4UtvOx+0Sl73NJCQKBgQDCEVrT7abaBc+s/sWRCdQ9znoNIfhypbG2\n'
                 'yrsN108Z8UsiGWajP/1NmQlBSS4GpqV/+OIC8KTuuyasknKMOiiM9CmCAk0v0hCr\n'
                 'DsMOlNi4HGw9LTwCKDkEZi32853h5bXb5nwCuEY5+AFMg3Q2lcLXFQKmsgAjCLxM\n'
                 'HGOhrXKDAwKBgG0iKS9DYnpzkH1YsH5bfeJ7UTig5CNbk6gfrg8t3MWwK1SB701J\n'
                 'QSvkiKKn56p59pQNSUNiCVCe4kQXg4ZisZzJ98uNA3N9Vkrv9eWX4+mFs12z8L2v\n'
                 'MJzMvtTqZvg4acgvnOy/PVdBpfPnIzrmOMtZUTTPh0dbOeGWmpUu+8tZAoGAKRnz\n'
                 '2p6ij9pbOZBb13P1d4GbZ9yh+eYN1WDqbOwE3MG13+rxSfHre9vFkgYlsVLqCkhz\n'
                 '1ZuR0t3gOvxpNjm7DN9JSzehkVc0IIZn2Va874FViz9hTjOmn7/kTEEcVxOHiKMv\n'
                 '8IOGnBBidgoBOu5M7bCNdzCLxt+6wYPhtgQ+FHECgYEAmkZMHGA1Gwg0cQt5jJd3\n'
                 '/BYfx2i0RnlMIl7YMLvPpsti+3n33rkD7OJFrEBblIEfwuwy/8xEGXO+aSSyFdRP\n'
                 '14OhSujEaRhg/69Vqd5eue84+eWN0t3+v8yZ0TVC2GNCyjjNBHL+mO59ZIPuEFid\n'
                 'xEOOWmVHUHau/aQpj7l9pKY=\n'
                 '-----END PRIVATE KEY-----\n',
  'private_key_id': 'fcbac8fc5dc2828fa5ca3fbf7550f9f66886e6dd',
  'project_id': 'genzvpn',
  'token_uri': 'https://oauth2.googleapis.com/token',
  'type': 'service_account',
  'universe_domain': 'googleapis.com'}
