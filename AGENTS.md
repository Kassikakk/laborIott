# laborIott lab equipment management system - agent instructions

## Project description

laborIott is a system to manage various measurement equipment connected to one or more devices which in turn are connected by the local area network. It is written in Python using object oriented programming principles. The communication over LAN is accomplished via ZeroMQ protocol, thus enabling spatially separated equipment to work in a coordinated manner, as well as fascilitate data retrieval from equipment for which only drivers for a certain OS (Windows or Linux) exist. Abstraction layers include:

* adapter - represents an abstract data channel such as USB or serial port, special cases include SDKAdapter (connects to .dll or .so shipped with the instrument and mediating further data exchange) and ZMQAdapter (mediating the data exchange over LAN and connecting to a server object)
* instrument - represents the physical instrument talking to an adapter and exposing instrument's parameters and functions
* VInst or virtual instrument - represents the instruments reflection to user, has UI and can be used to operate this individual instrument from user's device
* procedure - represents a collection of VInst and manages them in a concerted way to perform a more complex action.
* server - exposes a locally connected instrument + adapter to the ZMQAdapter to send and receive data over LAN.


## Scope of activity on the project

We are currently aiming to do the following:

* Generally review the codebase and identify any major problems or deviations from best practices
* correct these problems and do some general codebase cleanup
* incrementally develop individual parts of the system as required. No major overhaul is planned at this time.
