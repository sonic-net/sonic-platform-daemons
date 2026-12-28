from setuptools import setup

setup(
    name='sonic-provisiond',
    version='1.0',
    description='Chassis module provisioning daemon for SONiC',
    license='Apache 2.0',
    author='SONiC Team',
    author_email='linuxnetdev@microsoft.com',
    url='https://github.com/sonic-net/sonic-platform-daemons',
    scripts=[
        'scripts/provisiond',
    ],
    setup_requires=[
        'pytest-runner',
        'wheel'
    ],
    install_requires=[
        'sonic-py-common',
    ],
    tests_require=[
        'pytest',
        'pytest-cov',
    ],
    classifiers=[
        'Development Status :: 4 - Beta',
        'Environment :: No Input/Output (Daemon)',
        'Intended Audience :: Developers',
        'Intended Audience :: Information Technology',
        'Intended Audience :: System Administrators',
        'License :: OSI Approved :: Apache Software License',
        'Natural Language :: English',
        'Operating System :: POSIX :: Linux',
        'Programming Language :: Python :: 3',
        'Topic :: System :: Hardware',
    ],
    keywords='sonic SONiC chassis module linecard provisioning daemon provisiond',
    test_suite='setup.get_test_suite'
)
